"""Exotel (India) calls, all offline: dialling with the Connect Voice AI API, status callbacks, and the audio-stream
bridge (AI agent conversation and message calls) with fake speech engines in place of Telnyx speech."""
import asyncio
import base64
import io
import wave

import httpx
import pytest
from sqlalchemy import select
from starlette.websockets import WebSocketDisconnect

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.voice import VoiceCall
from app.providers.voice import factory
from app.providers.voice.base import CallScript, OutboundCall, TransientVoiceError
from app.providers.voice.exotel import ExotelVoiceProvider, parse_callback
from app.services.voice import ai, exotel_stream, relay, script
from tests import test_voice_ai
from tests.test_voice_ai import _live_call

# Fixtures shared with the AI-agent tests.
app_in = test_voice_ai.app_in
_clean_call_log = test_voice_ai._clean_call_log

PCM = b"\x01\x00" * 800  # 100 ms of audio


# ------------------------------------------------------------------ dialling


def test_exotel_dials_the_number_with_a_bidirectional_stream(monkeypatch):
    sent = {}

    def fake_post(url, data, auth, timeout):
        sent.update(url=url, data=dict(data), auth=auth)
        return httpx.Response(200, json={"Call": {"Sid": "ex-sid-1", "Status": "in-progress"}})

    monkeypatch.setattr(httpx, "post", fake_post)
    p = ExotelVoiceProvider("key", "token", "acme1", "api.in.exotel.com")
    res = p.place(OutboundCall(to="+919876543210", caller_id="+911401234567", script=CallScript(steps=()),
                               status_callback="https://x/api/v1/webhooks/voice/exotel/s3cret",
                               meta={"state": {"c": "call-1", "a": 2}, "time_limit_secs": 360,
                                     "stream_url": "wss://x/api/v1/public/voice/exotel/call-1/tok/ws"}))
    assert res.accepted and res.provider_call_id == "ex-sid-1"
    assert sent["url"] == "https://api.in.exotel.com/v1/Accounts/acme1/Calls/connect.json"
    assert sent["auth"] == ("key", "token")
    d = sent["data"]
    assert d["From"] == "+919876543210" and d["CallerId"] == "+911401234567"
    assert d["StreamUrl"].endswith("/exotel/call-1/tok/ws") and d["StreamType"] == "bidirectional"
    assert d["CustomField"] == "call-1:2" and d["TimeLimit"] == "360"
    assert d["StatusCallbackContentType"] == "application/json"
    assert {d["StatusCallbackEvents[0]"], d["StatusCallbackEvents[1]"]} == {"answered", "terminal"}

    monkeypatch.setattr(httpx, "post", lambda *a, **k: httpx.Response(
        400, json={"RestException": {"Status": 400, "Message": "Invalid 'From' specified"}}))
    bad = p.place(OutboundCall(to="+91", caller_id="+911401234567", script=CallScript(steps=()),
                               meta={"stream_url": "wss://x"}))
    assert not bad.accepted and bad.error_message == "Invalid 'From' specified"
    monkeypatch.setattr(httpx, "post", lambda *a, **k: httpx.Response(503))
    with pytest.raises(TransientVoiceError):
        p.place(OutboundCall(to="+919876543210", caller_id="+911401234567", script=CallScript(steps=()),
                             meta={"stream_url": "wss://x"}))


def test_india_numbers_go_through_exotel_when_it_is_configured(monkeypatch):
    monkeypatch.setattr(settings, "VOICE_MODE", "live")
    for k, v in {"EXOTEL_API_KEY": "k", "EXOTEL_API_TOKEN": "t", "EXOTEL_ACCOUNT_SID": "sid",
                 "TELNYX_API_KEY": "tk", "TELNYX_CONNECTION_ID": "conn"}.items():
        monkeypatch.setattr(settings, k, v)
    provider, name = factory.provider_for("exotel")
    assert name == "exotel" and isinstance(provider, ExotelVoiceProvider)
    assert factory.provider_for("telnyx")[1] == "telnyx"  # the US stays on Telnyx
    monkeypatch.setattr(settings, "TELNYX_API_KEY", None)  # Exotel calls need Telnyx speech
    assert factory.provider_for("exotel")[1] == "simulation"
    assert "TELNYX_API_KEY" in factory.live_credentials_missing("exotel")
    url = script.exotel_stream_url("0b1c7c1e-1111-4222-8333-944455556666")
    assert "/public/voice/exotel/0b1c7c1e-1111-4222-8333-944455556666/" in url and url.startswith("ws") and url.endswith("/ws")


# ------------------------------------------------------------------ status callbacks


def test_exotel_callbacks_record_the_answer_and_the_billed_talk_time(app_in):
    a = app_in
    call_id, cid = _live_call(a)
    with SessionLocal() as db:
        call = db.get(VoiceCall, call_id)
        call.provider, call.status, call.answered_at, call.ended_at = "exotel", "ringing", None, None
        other = db.scalar(select(VoiceCall).where(VoiceCall.campaign_id == cid, VoiceCall.id != call_id))
        other.provider, other.status, other.answered_at, other.ended_at = "exotel", "ringing", None, None
        db.commit()
        attempt, other_id, other_attempt = call.attempts, other.id, other.attempts
    hook = "/api/v1/webhooks/voice/exotel"
    body = {"CallSid": "ex-1", "EventType": "answered", "Status": "in-progress", "CustomField": f"{call_id}:{attempt}"}
    assert a.client.post(f"{hook}/wrong", json=body).status_code == 401
    assert a.client.post(f"{hook}/dev", json=body).status_code == 204
    with SessionLocal() as db:
        call = db.get(VoiceCall, call_id)
        assert call.answered_at is not None and call.provider_call_id

    done = {**body, "EventType": "terminal", "Status": "completed", "ConversationDuration": 75,
            "Legs": [{"OnCallDuration": 80, "Status": "completed"}]}
    assert a.client.post(f"{hook}/dev", json=done).status_code == 204
    a.client.post(f"{hook}/dev", json=done)  # a retried callback changes nothing
    with SessionLocal() as db:
        call = db.get(VoiceCall, call_id)
        assert call.status == "completed" and call.duration_seconds == 75 and call.billable_minutes == 2
        assert call.cost is not None and call.cost > 0

    # Form-encoded callbacks work too; a busy line is a retryable outcome, an earlier attempt's event is ignored.
    a.client.post(f"{hook}/dev", data={"CallSid": "ex-2", "EventType": "terminal", "Status": "busy",
                                       "CustomField": f"{other_id}:{other_attempt + 5}"})
    with SessionLocal() as db:
        assert db.get(VoiceCall, other_id).status == "ringing"
    a.client.post(f"{hook}/dev", data={"CallSid": "ex-3", "EventType": "terminal", "Status": "busy",
                                       "CustomField": f"{other_id}:{other_attempt}"})
    with SessionLocal() as db:
        assert db.get(VoiceCall, other_id).status in ("busy", "queued")
    assert parse_callback({"CallSid": "x", "Status": "COMPLETED", "Legs": [{"OnCallDuration": "12"}],
                           "CustomField": "id:3"})["talk_seconds"] == 12


# ------------------------------------------------------------------ the audio stream


class Wire:
    """Plays Exotel's side of the stream: feeds events in and echoes our marks once the audio 'played'."""

    def __init__(self, echo_marks: bool = True):
        self.inbox: asyncio.Queue = asyncio.Queue()
        self.sent: list[dict] = []
        self.echo = echo_marks

    async def receive(self):
        return await self.inbox.get()

    async def send(self, msg):
        self.sent.append(msg)
        if msg["event"] == "mark" and self.echo:
            await self.inbox.put({"event": "mark", "stream_sid": "MZ1", "mark": msg["mark"]})

    async def close(self):
        await self.inbox.put(None)

    def events(self, kind):
        return [m for m in self.sent if m["event"] == kind]


class FakeTTS:
    def __init__(self):
        self.spoken: list[str] = []

    async def synthesize(self, text, voice):
        self.spoken.append(text)
        yield PCM
        yield PCM[:500]  # a partial frame: padded to whole 20 ms frames


def test_exotel_stream_runs_the_agent_conversation(app_in, monkeypatch):
    a = app_in
    call_id, _ = _live_call(a, transfer="+919876511111")
    seen = {}

    async def fake_stream(agent, messages, values):
        seen["agent"], seen["messages"] = agent, messages
        for piece in ["Great to hear. ", "Thanks for your time, goodbye! [END", "_CALL]"]:
            yield "text", piece
        yield "done", "end_turn"

    monkeypatch.setattr(ai, "stream_reply", fake_stream)
    holder = {}

    class FakeSTT:
        def __init__(self, lang):
            self.lang, self.bytes = lang, 0

        async def connect(self):
            pass

        async def send(self, pcm):
            self.bytes += len(pcm)

        async def results(self):
            holder["stt"] = self
            while not holder["bridge"].listening:
                await asyncio.sleep(0.01)
            await holder["wire"].inbox.put({"event": "media", "media": {"payload": base64.b64encode(PCM).decode()}})
            await asyncio.sleep(0.05)
            yield {"text": "Yes, I want", "final": False, "utterance_end": False}
            yield {"text": "Yes, I want solar panels.", "final": True, "utterance_end": False}
            yield {"text": "", "final": True, "utterance_end": True}
            await asyncio.sleep(30)

        async def close(self):
            pass

    async def go():
        wire, tts = Wire(), FakeTTS()
        bridge = exotel_stream.ExotelBridge(call_id, wire.receive, wire.send, stt_factory=FakeSTT, tts=tts,
                                            close=wire.close)
        holder["bridge"], holder["wire"] = bridge, wire
        await wire.inbox.put({"event": "connected"})
        await wire.inbox.put({"event": "start", "stream_sid": "MZ1", "start": {"stream_sid": "MZ1"}})
        await asyncio.wait_for(bridge.run(), 20)
        return wire, tts

    wire, tts = asyncio.run(go())
    assert tts.spoken[0].startswith("Hi Asha")  # the greeting, then the reply sentence by sentence
    assert tts.spoken[1:] == ["Great to hear.", "Thanks for your time, goodbye!"]
    media = wire.events("media")
    assert media and all(len(base64.b64decode(m["media"]["payload"])) % 320 == 0 for m in media)
    assert all(m["stream_sid"] == "MZ1" for m in media)
    assert wire.sent[-1] == {"event": "stop", "stream_sid": "MZ1"}  # ending the stream ends the call
    assert holder["stt"].lang == "en-IN" and holder["stt"].bytes == len(PCM)
    assert "transfer_number" not in seen["agent"]  # no mid-call hand-off on Exotel: the agent offers a call back
    assert seen["messages"][-1] == {"role": "user", "content": "Yes, I want solar panels."}
    with SessionLocal() as db:
        call = db.get(VoiceCall, call_id)
        assert [t["role"] for t in call.transcript] == ["assistant", "user", "assistant"]
        assert call.transcript[2]["text"] == "Great to hear. Thanks for your time, goodbye!"
        assert call.answered_at is not None


def test_talking_over_the_agent_stops_it_and_drops_the_rest_of_the_reply():
    async def go():
        wire = Wire(echo_marks=False)  # nothing has finished playing yet
        tts = FakeTTS()
        b = exotel_stream.ExotelBridge("c", wire.receive, wire.send, stt_factory=lambda lang: None, tts=tts)
        b.sid, b.info = "MZ1", {"ai": True, "voice": "v"}
        speaker = asyncio.create_task(b._speaker())
        b._owed = 1
        await b._from_relay({"type": "text", "token": "First sentence. Second one", "last": False})
        await asyncio.sleep(0.05)
        assert b.speaking() and tts.spoken == ["First sentence."]
        await b.barge_in()
        b._drop = b._owed
        assert wire.events("clear") and not b.speaking()
        await b._from_relay({"type": "text", "token": " is dropped.", "last": True})
        await asyncio.sleep(0.05)
        speaker.cancel()
        return b, tts

    b, tts = asyncio.run(go())
    assert tts.spoken == ["First sentence."] and b._drop == 0 and b._owed == 0 and b._tokens == ""


def test_message_call_plays_the_message_and_honours_press_9(monkeypatch):
    pressed = []
    monkeypatch.setattr(exotel_stream, "mark_answered", lambda call_id, sid: None)
    monkeypatch.setattr(exotel_stream, "record_keypress", lambda call_id, attempt, d: pressed.append(d))
    info = {"ai": False, "language": "en-IN", "voice": "v", "attempt": 1, "opt_out": True,
            "steps": [{"kind": "say", "text": "Your order has shipped.", "url": None, "voice": "v"}],
            "prompt": {"text": "Press 9 to stop these calls.", "voice": "v"}}

    async def go():
        wire, tts = Wire(), FakeTTS()

        async def send(msg):
            await wire.send(msg)
            if msg["event"] == "mark" and tts.spoken[-1].startswith("Press 9"):
                await wire.inbox.put({"event": "dtmf", "dtmf": {"digit": "9"}})

        b = exotel_stream.ExotelBridge("call-x", wire.receive, send, tts=tts, loader=lambda cid: info,
                                       close=wire.close)
        await wire.inbox.put({"event": "start", "stream_sid": "MZ2"})
        await asyncio.wait_for(b.run(), 20)
        return wire, tts

    wire, tts = asyncio.run(go())
    assert tts.spoken == ["Your order has shipped.", "Press 9 to stop these calls.", exotel_stream.OPT_OUT_BYE]
    assert pressed == ["9"] and wire.sent[-1]["event"] == "stop"


def test_wav_recordings_become_8khz_mono_and_mp3_is_refused():
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x10\x00\x30\x00" * 16000)  # one second of stereo 16 kHz
    pcm = exotel_stream.wav_to_pcm(buf.getvalue())
    assert len(pcm) == 16000  # one second of mono 8 kHz, 2 bytes a sample
    assert pcm[:2] == b"\x20\x00"  # the two channels averaged
    assert exotel_stream.wav_to_pcm(b"ID3\x04\x00 not a wav") is None


def test_the_stream_socket_needs_the_call_token(app_in):
    a = app_in
    call_id, _ = _live_call(a)
    with pytest.raises(WebSocketDisconnect):
        with a.client.websocket_connect(f"/api/v1/public/voice/exotel/{call_id}/forged/ws") as ws:
            ws.receive_text()
    other = relay.ws_token("00000000" + call_id[8:])
    with pytest.raises(WebSocketDisconnect):
        with a.client.websocket_connect(f"/api/v1/public/voice/exotel/{call_id}/{other}/ws") as ws:
            ws.receive_text()


# ------------------------------------------------------------------ turn-taking (interruptions, silence, voicemail, fillers)


def _bridge(wire, tts, stt=None, **info):
    b = exotel_stream.ExotelBridge("c1", wire.receive, wire.send, stt_factory=stt or (lambda lang: None), tts=tts,
                                   close=wire.close)
    b.sid = "MZ9"
    b.info = {"ai": True, "voice": "v", "language": "en-IN", "test": False, **info}
    return b


def _stt(lines):
    class FakeSTT:
        def __init__(self, lang):
            pass

        async def connect(self):
            pass

        async def send(self, pcm):
            pass

        async def results(self):
            for r in lines:
                yield {"utterance_end": False, **r}
                await asyncio.sleep(0.01)

        async def close(self):
            pass

    return FakeSTT


def test_only_real_words_interrupt_the_agent():
    assert not exotel_stream.interrupts("mm-hmm")
    assert not exotel_stream.interrupts("haan ji")
    assert not exotel_stream.interrupts("Okay.")
    assert not exotel_stream.interrupts("हाँ जी")
    assert exotel_stream.interrupts("wait")
    assert exotel_stream.interrupts("No")
    assert exotel_stream.interrupts("tell me more")
    assert not exotel_stream.interrupts("Rahul")  # one ordinary word isn't enough

    async def go():
        wire, tts = Wire(echo_marks=False), FakeTTS()
        b = _bridge(wire, tts, _stt([{"text": "mm-hmm", "final": True}, {"text": "okay", "final": False},
                                     {"text": "wait a second", "final": False}]))
        b._vm_done, b.listening = True, True
        b._spawn(b._speaker())
        b.speak("Our panels come with a twenty five year warranty.")
        await asyncio.sleep(0.05)
        assert b.speaking()
        await b._listen()
        return wire, b

    wire, b = asyncio.run(go())
    assert len(wire.events("clear")) == 1  # only "wait a second" stopped the agent
    assert b._relay_q.get_nowait()["type"] == "interrupt"
    assert b._pending == ""  # "mm-hmm" over the agent was not taken as a turn


def test_silence_checks_in_then_says_goodbye(monkeypatch):
    monkeypatch.setattr(exotel_stream, "SILENCE_CHECK", 0.2)
    monkeypatch.setattr(exotel_stream, "SILENCE_END", 0.2)

    async def go():
        wire, tts = Wire(), FakeTTS()
        b = _bridge(wire, tts)
        b.listening = True
        b._spawn(b._speaker())
        b._spawn(b._silence_watch())
        await asyncio.wait_for(b.run(), 10)
        return wire, tts

    wire, tts = asyncio.run(go())
    assert tts.spoken == [exotel_stream.STILL_THERE["en"], exotel_stream.SILENCE_BYE["en"]]
    assert wire.sent[-1] == {"event": "stop", "stream_sid": "MZ9"}


def test_voicemail_greetings_end_the_call_without_talking(monkeypatch):
    machines = []
    monkeypatch.setattr(exotel_stream, "mark_machine", lambda call_id: machines.append(call_id))

    async def go(lines, verdict=None, **info):
        async def judge(heard):
            return verdict

        monkeypatch.setattr(ai, "looks_like_voicemail", judge)
        wire, tts = Wire(), FakeTTS()
        b = _bridge(wire, tts, _stt(lines), **info)
        await b._listen()
        await asyncio.sleep(0.05)
        return wire, b

    # A known phrase (a network announcement), heard while the greeting still plays.
    wire, b = asyncio.run(go([{"text": "The number you have dialled is switched off.", "final": True}]))
    assert machines == ["c1"] and wire.sent[-1]["event"] == "stop" and b._relay_q.empty()
    # A longer opening the AI judges to be a voicemail greeting.
    wire, b = asyncio.run(go([{"text": "Hi, you've reached Priya, I'll get back to you soon, thanks", "final": True}],
                             verdict=True))
    assert machines == ["c1", "c1"] and wire.sent[-1]["event"] == "stop"
    # A person: the call carries on.
    wire, b = asyncio.run(go([{"text": "Hello, yes, who is this calling me today please", "final": True}],
                             verdict=False))
    assert len(machines) == 2 and not wire.events("stop") and b._vm_done
    # Test calls ring your own phone: no voicemail check.
    wire, b = asyncio.run(go([{"text": "Please leave a message after the tone.", "final": True}], test=True))
    assert len(machines) == 2 and not wire.events("stop")


def test_a_slow_reply_gets_a_filler_that_isnt_part_of_the_reply(monkeypatch):
    monkeypatch.setattr(exotel_stream, "FILLER_AFTER", 0.05)

    async def go(delay):
        wire, tts = Wire(echo_marks=False), FakeTTS()
        b = _bridge(wire, tts)
        b._vm_done = True
        b._spawn(b._speaker())
        b._pending = "What does it cost?"
        await b._flush()
        assert b._relay_q.get_nowait()["voicePrompt"] == "What does it cost?"
        await asyncio.sleep(delay)
        await b._from_relay({"type": "text", "token": "About five lakh rupees.", "last": True})
        await asyncio.sleep(0.05)
        return b, tts

    b, tts = asyncio.run(go(0.2))
    assert tts.spoken == ["One moment.", "About five lakh rupees."]
    assert [text for text, _ in b._marks.values()] == [None, "About five lakh rupees."]  # the filler isn't "heard"
    b, tts = asyncio.run(go(0))
    assert tts.spoken == ["About five lakh rupees."]  # a quick reply needs no filler


def test_regular_exophones_place_service_and_test_calls_but_never_promotional_ones():
    from app.services.voice import numbers, rules

    assert rules.validate_caller("IN", "exophone", "+914048957077") is None
    assert rules.validate_caller("IN", "exophone", "+919513886363") is None
    assert rules.validate_caller("IN", "exophone", "+9140489") is not None
    # TRAI: promotional calls only from 140-series numbers; service/transactional also from a regular ExoPhone.
    assert numbers.kinds_for("IN", "promotional") == ("series_140",)
    assert numbers.kinds_for("IN", "service") == ("series_160", "exophone")
    assert not rules.caller_fits_category("IN", "exophone", "promotional")
    assert rules.caller_fits_category("IN", "exophone", "transactional")
    # A test call rings your own phone: any India pool number may place it, the category's own kinds first.
    assert numbers.test_kinds("IN", "promotional") == ("series_140", "series_160", "exophone")
    assert numbers.test_kinds("US", "promotional") == ("local", "toll_free")
