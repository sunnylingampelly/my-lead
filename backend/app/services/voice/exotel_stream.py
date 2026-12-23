"""What is said and heard on a live call, over the provider's bidirectional audio stream. Written for Exotel
(Connect Voice AI); Twilio and Plivo streams run through the same bridge with their own message format
(services/voice/wire.py). Inbound calls (an AI agent answering the business's own number) use it too.

Exotel opens /api/v1/public/voice/exotel/{call_id}/{token}/ws when the person answers and sends JSON events:
connected, start (stream_sid), media (base64 16-bit PCM, 8 kHz, 20 ms a frame), dtmf, mark (a mark we sent has
played) and stop. We send media (our audio, 100 ms a frame, multiples of 320 bytes), mark, clear (drop queued
audio: barge-in) and stop (end the stream, which ends the call).

AI agent calls: the conversation is the same RelaySession that runs Telnyx calls (agent prompt, knowledge,
booking, "press 9", time limit, transcript). This bridge stands in for Telnyx Conversation Relay: Telnyx
speech-to-text turns the person's audio into prompts, the replies are spoken sentence by sentence with Telnyx
text-to-speech, and talking over the agent stops it (barge-in). The greeting always plays in full. A hand-off to
a colleague isn't possible on an Exotel stream, so the agent offers a call back instead.

Turn-taking on AI calls (ideas from Bolna, github.com/bolna-ai/bolna, MIT):
* Interruptions: the agent stops only for real words (two or more, or "stop"/"wait"); "mm-hmm", "haan", "okay"
  while it talks are acknowledgements, not turns.
* Silence: after SILENCE_CHECK seconds of quiet the agent asks if the person is still there; after SILENCE_END more
  it says goodbye and hangs up.
* Voicemail: what the call hears in its first VOICEMAIL_WINDOW seconds is checked for a voicemail greeting or a
  network announcement ("switched off", "not reachable"): known phrases at once, longer openings by the AI. The
  agent never talks to a machine: the call ends and is recorded as voicemail. (Exotel streams offer no
  answering-machine detection of their own; test calls skip this check.)
* Fillers: a short "One moment." when the reply takes longer than FILLER_AFTER seconds to start.

Message calls: each script step (text-to-speech or a WAV recording), then the "press 9" prompt, a keypress
window of 5 seconds and goodbye, as on Telnyx. Pressing 9 at any point opts out.

The bridge is transport-agnostic (receive/send callables) and takes its speech engines as arguments, so it is
tested without sockets. Database work runs in a thread.
"""
import array
import asyncio
import io
import re
import sys
import time
import wave
from collections.abc import Awaitable, Callable

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models import Contact
from app.models.voice import VoiceCall, VoiceCampaign
from app.providers.voice.telnyx import voice_for
from app.services.voice import ai, events, rules, script
from app.services.voice.relay import FINAL, RelaySession, _retry
from app.services.voice.wire import ExotelWire

log = get_logger(__name__)
RATE = 8000
FRAME = 320  # 20 ms of 16-bit mono audio at 8 kHz
CHUNK = 1600  # 100 ms per media event, as Exotel recommends
LEAD = 0.4  # at most this many seconds of our audio queued at Exotel (more is dropped there)
FLUSH_AFTER = 0.8  # quiet after a final transcript before the turn is answered
KEYPRESS_WINDOW = 5.0
SENTENCE = re.compile(r"^(.+?[.!?…])\s+", re.S)
OPT_OUT_BYE = "You will not receive further calls from us. Goodbye."

# Interruptions: words that only acknowledge (said while the agent talks, they don't stop it), and single words
# that do stop it.
BACKCHANNEL = {"hmm", "hm", "mm", "mhm", "mm-hmm", "uh-huh", "uh", "um", "ah", "oh", "ok", "okay", "haan", "han",
               "haa", "ha", "ji", "acha", "accha", "achha", "theek", "thik", "hai", "right", "yes", "yeah", "ya",
               "yep", "sure", "alright", "fine", "हाँ", "हां", "जी", "अच्छा", "ठीक", "है", "ओके"}
STOP_WORDS = {"stop", "wait", "hold", "ruko", "rukiye", "no", "nahi", "excuse", "रुको", "रुकिए", "नहीं"}
INTERRUPT_MIN_WORDS = 2
# Silence.
SILENCE_CHECK = 10.0
SILENCE_END = 8.0
STILL_THERE = {"en": "Are you still there?", "hi": "क्या आप लाइन पर हैं?",
               "ta": "நீங்கள் இன்னும் லைனில் இருக்கிறீர்களா?", "te": "మీరు ఇంకా లైన్‌లో ఉన్నారా?"}
SILENCE_BYE = {"en": "It seems we've lost you. Someone from our team will follow up. Goodbye.",
               "hi": "लगता है आवाज़ नहीं आ रही। हमारी टीम आपसे संपर्क करेगी। धन्यवाद।",
               "ta": "உங்கள் குரல் கேட்கவில்லை. எங்கள் குழு உங்களைத் தொடர்பு கொள்ளும். நன்றி.",
               "te": "మీ మాట వినిపించడం లేదు. మా టీమ్ మిమ్మల్ని సంప్రదిస్తుంది. ధన్యవాదాలు."}
# Voicemail.
VOICEMAIL_WINDOW = 15.0
VOICEMAIL_AI_MIN_WORDS = 8
VOICEMAIL_PHRASES = (
    "leave a message", "leave your message", "after the tone", "after the beep", "at the tone", "voicemail",
    "voice mail", "mailbox", "record your message", "please record", "not available to take", "unable to take your",
    "cannot take your call", "can't take your call", "is not available", "not reachable", "switched off",
    "currently busy", "busy on another call", "the number you have dialled", "the number you have dialed",
    "the subscriber you have", "does not exist", "out of coverage", "उपलब्ध नहीं", "स्विच ऑफ", "पहुँच से बाहर",
    "पहुंच से बाहर", "व्यस्त है", "संदेश छोड़", "मौजूद नहीं")
# Fillers.
FILLER_AFTER = 1.5
FILLERS = {"en": ("One moment.", "Sure, just a second.", "Let me check."), "hi": ("एक सेकंड।", "जी, बस एक पल।"),
           "ta": ("ஒரு நிமிடம்.",), "te": ("ఒక్క నిమిషం.",)}


def _words(text: str) -> list[str]:
    return [w for w in (x.strip(".,!?।…\"'()") for x in text.lower().split()) if w]


def interrupts(text: str) -> bool:
    """Does this (partial) utterance, said while the agent talks, mean the person wants to speak?"""
    words = _words(text)
    if not words or all(w in BACKCHANNEL for w in words):
        return False
    return len(words) >= INTERRUPT_MIN_WORDS or words[0] in STOP_WORDS


def backchannel(text: str) -> bool:
    words = _words(text)
    return bool(words) and all(w in BACKCHANNEL for w in words)


def voicemail_phrase(text: str) -> bool:
    low = text.lower()
    return any(p in low for p in VOICEMAIL_PHRASES)


def _lang(info: dict | None) -> str:
    return ((info or {}).get("language") or "en").split("-")[0].lower()

Receive = Callable[[], Awaitable[dict | None]]
Send = Callable[[dict], Awaitable[None]]


# ------------------------------------------------------------------ database steps (run in a thread)


def load_call(call_id: str) -> dict | None:
    """What the stream needs to know about the call: AI or message, language and voice, the message script."""
    with SessionLocal() as db:
        call = db.get(VoiceCall, call_id)
        if call is None or call.status in FINAL:
            return None
        campaign = db.get(VoiceCampaign, call.campaign_id)
        snap = (campaign.snapshot if campaign else None) or {}
        agent = snap.get("agent") or {}
        lang = agent.get("language") or snap.get("language") or "en-IN"
        out = {"ai": snap.get("message_type") == "ai_agent", "language": lang, "attempt": call.attempts,
               "test": bool(campaign is not None and campaign.status == "test"),
               "inbound": snap.get("direction") == "inbound",
               "voice": voice_for(lang, agent.get("voice") or snap.get("voice")),
               "opt_out": bool(snap.get("opt_out_keypress", True)), "steps": [], "prompt": None}
        if not out["ai"]:
            contact = db.get(Contact, call.contact_id) if call.contact_id else None
            sc = script.build(snap, contact, call.id)
            out["steps"] = [{"kind": s.kind, "text": s.text, "url": s.url,
                             "voice": voice_for(s.language or lang, s.voice)} for s in sc.steps]
            if sc.gather_prompt is not None:
                g = sc.gather_prompt
                out["prompt"] = {"text": g.text, "voice": voice_for(g.language or lang, g.voice)}
        return out


def mark_answered(call_id: str, stream_sid: str, provider: str = "exotel") -> bool:
    """The stream starts when the person answers: record it even if the provider's "answered" callback is late or
    lost. Only one stream may run per call attempt: False when another one already did (a copied stream URL)."""
    with SessionLocal() as db:
        call = db.get(VoiceCall, call_id)
        if call is None or call.provider not in (provider, "simulation"):
            return False  # a stream for another provider's call
        claimed = events.apply(db, call, "answered", provider=provider,
                               provider_event_id=f"{call_id}:{call.attempts}:stream", answered_by="human")
        db.commit()
        return claimed


def stream_ended(call_id: str, seconds: int) -> None:
    """An outbound call's stream closed after this much talk time: bill at least that (see events.stream_talk_time)."""
    with SessionLocal() as db:
        call = db.get(VoiceCall, call_id)
        if call is not None and events.stream_talk_time(db, call, seconds):
            db.commit()


def finish_inbound(call_id: str, seconds: int, provider: str) -> None:
    """An inbound call ends when its stream does: the talk time is what the stream measured (0: the caller was
    gone before the agent answered)."""
    with SessionLocal() as db:
        call = db.get(VoiceCall, call_id)
        campaign = db.get(VoiceCampaign, call.campaign_id) if call is not None else None
        if campaign is None or (campaign.snapshot or {}).get("direction") != "inbound":
            return
        if call.status not in FINAL and seconds <= 0:
            events.apply(db, call, "no_answer", provider=provider, provider_event_id=f"{call_id}:inbound:end")
            db.commit()
            return
        if call is not None and call.status not in FINAL:
            events.apply(db, call, "completed", provider=provider, provider_event_id=f"{call_id}:inbound:end",
                         duration=max(int(seconds), 1), answered_by="human")
            db.commit()
            from app.tasks.voice import process_ai_call
            from app.workers.dispatch import dispatch

            dispatch(process_ai_call, call_id)


def mark_machine(call_id: str) -> None:
    """A voicemail greeting or network announcement answered: the call ends as "voicemail" when Exotel reports it."""
    with SessionLocal() as db:
        call = db.get(VoiceCall, call_id)
        if call is not None:
            call.answered_by = "machine"
            db.commit()


def record_keypress(call_id: str, attempt: int, digits: str, provider: str = "exotel") -> None:
    with SessionLocal() as db:
        call = db.get(VoiceCall, call_id)
        if call is not None:
            events.apply(db, call, "keypress", provider=provider,
                         provider_event_id=f"{call_id}:{attempt}:keypress", digits=digits)
            db.commit()


def recording_pcm(url: str) -> bytes | None:
    """A message recording as 8 kHz mono PCM. WAV only: MP3 can't be decoded here."""
    from app.services.voice import library

    token = url.rstrip("/").rsplit("/", 1)[-1]
    with SessionLocal() as db:
        found = library.read_audio(db, token)
    return wav_to_pcm(found[0]) if found else None


def wav_to_pcm(data: bytes) -> bytes | None:
    """16-bit (or 8-bit) PCM WAV, any rate, mono or stereo -> 16-bit mono 8 kHz. None if it isn't PCM WAV."""
    try:
        with wave.open(io.BytesIO(data)) as w:
            channels, width, rate = w.getnchannels(), w.getsampwidth(), w.getframerate()
            frames = w.readframes(w.getnframes())
    except (wave.Error, EOFError):
        return None
    if width == 1:
        samples = array.array("h", ((b - 128) << 8 for b in frames))
    elif width == 2:
        samples = array.array("h")
        samples.frombytes(frames[: len(frames) // 2 * 2])
        if sys.byteorder == "big":
            samples.byteswap()
    else:
        return None
    if channels > 1:
        samples = array.array("h", (sum(samples[i:i + channels]) // channels
                                    for i in range(0, len(samples) - channels + 1, channels)))
    if rate != RATE and len(samples) > 1:
        n = int(len(samples) * RATE / rate)
        step = rate / RATE
        out = array.array("h", [0]) * n
        last = len(samples) - 1
        for i in range(n):
            x = i * step
            j = int(x)
            k = min(j + 1, last)
            f = x - j
            out[i] = int(samples[j] * (1 - f) + samples[k] * f)
        samples = out
    if sys.byteorder == "big":
        samples.byteswap()
    return samples.tobytes()


# ------------------------------------------------------------------ the conversation


class _AgentSession(RelaySession):
    """The Telnyx conversation, fed by the bridge instead of Conversation Relay."""

    def __init__(self, bridge: "ExotelBridge", receive, send, streamer=None):
        super().__init__(bridge.call_id, receive, send, streamer)
        self.bridge = bridge

    async def on_setup(self, msg: dict) -> None:
        await super().on_setup(msg)
        if self.agent is None:
            return
        # No mid-call hand-off on an Exotel stream: without a transfer number the agent offers a call back.
        self.agent = {k: v for k, v in self.agent.items() if k != "transfer_number"}
        opening = next((t["text"] for t in self.transcript if t.get("role") == "assistant"), "")
        self.bridge.greet(opening)


class ExotelBridge:
    def __init__(self, call_id: str, receive: Receive, send: Send, *, stt_factory=None, tts=None, loader=None,
                 close: Callable[[], Awaitable[None]] | None = None, streamer=None, wire=None):
        from app.services.voice.speech import TelnyxSpeechToText, TelnyxTextToSpeech

        self.call_id, self._receive, self._send, self._close = call_id, receive, send, close
        self.wire = wire or ExotelWire()
        self._answered_at: float | None = None
        self._rejected = False  # another stream already runs this call
        self._stt_factory = stt_factory or TelnyxSpeechToText
        self._tts = tts or TelnyxTextToSpeech()
        self._load = loader or load_call
        self._streamer = streamer
        self.sid: str | None = None
        self.info: dict | None = None
        self.closed = False
        self._stt = None
        self._tasks: list[asyncio.Task] = []
        self.session: _AgentSession | None = None
        self._session_task: asyncio.Task | None = None
        self._relay_q: asyncio.Queue = asyncio.Queue()
        self._digits: asyncio.Queue = asyncio.Queue()
        # Speaking: items (generation, text, pcm, voice, done) are synthesised and played in order.
        self._say: asyncio.Queue = asyncio.Queue()
        self._gen = 0
        self._busy = False
        self._buf = b""
        self._play_until = 0.0
        self._marks: dict[str, tuple[str | None, asyncio.Event]] = {}
        self._mark_n = 0
        self.heard: list[str] = []  # sentences of the current reply that have played
        # Listening (AI calls).
        self.listening = False  # false during the greeting: what's said over it isn't a turn
        self._pending = ""
        self._flush_task: asyncio.Task | None = None
        self._tokens = ""
        self._owed = 0  # replies the conversation still owes (one per prompt)
        self._drop = 0  # replies to discard: the person talked over them
        self._prompted = False  # message calls: the "press 9" prompt has started
        self._ending = False  # the conversation said goodbye: no more check-ins
        self._quiet_since = time.monotonic()
        self._checked_in = False  # "Are you still there?" was asked
        self._started = time.monotonic()
        self._early = ""  # what the call heard first (voicemail check)
        self._vm_done = False  # the voicemail check is over (person, machine, or window passed)
        self._vm_task: asyncio.Task | None = None
        self._turn_n = 0
        self._reply_started = False
        self._filler_n = 0

    # -------------------------------------------------------------- lifecycle

    async def run(self) -> None:
        try:
            while not self.closed:
                msg = await self._receive()
                if msg is None:
                    break
                await self.on_event(msg)
        finally:
            self.closed = True
            talk = int(time.monotonic() - self._answered_at + 0.999) if self._answered_at is not None else 0
            try:
                if self._rejected:
                    pass
                elif self.info is None or self.info.get("inbound"):  # finish_inbound ignores outbound calls
                    await asyncio.to_thread(_retry, finish_inbound, self.call_id, talk, self.wire.name)
                elif talk:
                    await asyncio.to_thread(_retry, stream_ended, self.call_id, talk)
            except Exception:  # noqa: BLE001 - the stale-call sweep closes it later
                log.exception("stream_finish_failed", call_id=self.call_id)
            if self._session_task is not None:
                await self._relay_q.put(None)
                try:
                    await asyncio.wait_for(self._session_task, 5)
                except Exception:  # noqa: BLE001 - the transcript is saved by the session itself
                    log.warning("exotel_session_end_slow", call_id=self.call_id)
            for t in self._tasks:
                t.cancel()
            if self._stt is not None:
                await self._stt.close()

    def _spawn(self, coro) -> asyncio.Task:
        t = asyncio.create_task(coro)
        self._tasks.append(t)
        return t

    async def _out(self, msg: dict) -> None:
        if not self.closed:
            await self._send(msg)

    async def hangup(self) -> None:
        if self.closed:
            return
        if self.sid:
            stop = self.wire.stop(self.sid)
            if stop is not None:
                await self._send(stop)
        self.closed = True
        if self._close is not None:
            await self._close()

    async def on_event(self, msg: dict) -> None:
        e = self.wire.parse(msg)
        ev = e.kind
        if ev == "start":
            await self.on_start(e.sid)
        elif ev == "media":
            if self._stt is not None and e.pcm:
                try:
                    await self._stt.send(e.pcm)
                except Exception:  # noqa: BLE001 - the listener notices a dead stream
                    log.debug("stt_send_failed", call_id=self.call_id)
        elif ev == "dtmf":
            digit = e.digit
            if not digit or self.info is None:
                return
            if self.info["ai"]:
                if digit == rules.OPT_OUT_DIGIT:
                    await self.barge_in()
                await self._relay_q.put({"type": "dtmf", "digit": digit})
            else:
                self._digits.put_nowait(digit)
        elif ev == "mark":
            found = self._marks.pop(e.name, None)
            if found is not None:
                text, done = found
                if text:
                    self.heard.append(text)
                done.set()
        elif ev == "stop":
            self.closed = True

    async def on_start(self, sid: str) -> None:
        if self.sid:
            return
        self.sid = sid
        self.info = await asyncio.to_thread(_retry, self._load, self.call_id)
        if self.info is None:
            await self.hangup()
            return
        if not await asyncio.to_thread(_retry, mark_answered, self.call_id, self.sid, self.wire.name):
            log.warning("stream_rejected_second", call_id=self.call_id)
            self.info, self._rejected = None, True
            if self._close is not None:
                await self._close()
            return
        self._answered_at = time.monotonic()
        self._spawn(self._speaker())
        if self.info["ai"]:
            self._started = time.monotonic()
            self._vm_done = bool(self.info.get("test"))  # a test call rings your own phone: no voicemail check
            self._spawn(self._listen())
            self._spawn(self._silence_watch())
            self.session = _AgentSession(self, self._relay_q.get, self._from_relay, self._streamer)
            self._session_task = asyncio.create_task(self.session.run())
            await self._relay_q.put({"type": "setup"})
        else:
            self._spawn(self._message())

    # -------------------------------------------------------------- speaking

    def speak(self, text: str | None = None, *, pcm: bytes | None = None, voice: str | None = None,
              heard: bool = True) -> asyncio.Event:
        """Queue speech. heard=False (fillers): not counted as part of the agent's reply when interrupted."""
        done = asyncio.Event()
        self._say.put_nowait((self._gen, text, pcm, voice or (self.info or {}).get("voice"), done, heard))
        return done

    def _say_line(self, line: str) -> asyncio.Event:
        """A line the bridge itself says (silence check-in): spoken and kept in the transcript."""
        if self.session is not None:
            self.session._turn("assistant", line)
        return self.speak(line)

    def speaking(self) -> bool:
        return self._busy or bool(self._marks) or not self._say.empty()

    def greet(self, text: str) -> None:
        done = self.speak(text)

        async def open_ears():
            await self._wait(done, 60)
            self.listening = True

        self._spawn(open_ears())

    async def _wait(self, done: asyncio.Event, timeout: float) -> None:
        try:
            await asyncio.wait_for(done.wait(), timeout)
        except TimeoutError:
            log.warning("exotel_mark_timeout", call_id=self.call_id)

    async def _speaker(self) -> None:
        while True:
            gen, text, pcm, voice, done, heard = await self._say.get()
            if gen != self._gen or self.closed:
                done.set()
                continue
            self._busy = True
            try:
                if pcm is not None:
                    await self._play(pcm, gen)
                elif text:
                    try:
                        async for chunk in self._tts.synthesize(text, voice):
                            if gen != self._gen:
                                break
                            await self._play(chunk, gen)
                    except Exception:  # noqa: BLE001 - a sentence that can't be spoken is skipped, not fatal
                        log.warning("exotel_tts_failed", call_id=self.call_id)
                if gen == self._gen and not self.closed:
                    await self._flush_audio(gen)
                    self._mark_n += 1
                    name = f"m{self._mark_n}"
                    self._marks[name] = (text if heard else None, done)
                    await self._out(self.wire.mark(self.sid, name))
                else:
                    done.set()
            finally:
                self._busy = False

    async def _play(self, pcm: bytes, gen: int) -> None:
        self._buf += pcm
        while len(self._buf) >= CHUNK and gen == self._gen:
            frame, self._buf = self._buf[:CHUNK], self._buf[CHUNK:]
            await self._frame(frame, gen)

    async def _flush_audio(self, gen: int) -> None:
        if self._buf:
            frame = self._buf + b"\x00" * (-len(self._buf) % FRAME)  # a partial frame would play short
            self._buf = b""
            await self._frame(frame, gen)

    async def _frame(self, frame: bytes, gen: int) -> None:
        ahead = self._play_until - time.monotonic()
        if ahead > LEAD:
            await asyncio.sleep(ahead - LEAD)
        if gen != self._gen or self.closed:
            return
        self._play_until = max(self._play_until, time.monotonic()) + len(frame) / (2 * RATE)
        await self._out(self.wire.media(self.sid, frame))

    async def barge_in(self) -> None:
        """Stop talking now: drop queued speech and the audio Exotel hasn't played yet."""
        self._gen += 1
        self._buf, self._play_until, self._tokens = b"", 0.0, ""
        while not self._say.empty():
            self._say.get_nowait()[-1].set()
        for _text, done in self._marks.values():
            done.set()
        self._marks.clear()
        await self._out(self.wire.clear(self.sid))

    # -------------------------------------------------------------- AI agent calls

    async def _listen(self) -> None:
        lang = (self.info or {}).get("language") or "en-IN"
        self._stt = self._stt_factory(lang)
        try:
            await self._stt.connect()
        except Exception:  # noqa: BLE001 - without speech-to-text the agent can't hear: end politely
            log.exception("exotel_stt_connect_failed", call_id=self.call_id)
            self._stt = None
            await self._say_and_end(ai.ERROR_LINE)
            return
        async for r in self._stt.results():
            if self.closed:
                return
            text = r.get("text") or ""
            if text and r.get("final") and not self._vm_done:
                await self._voicemail_check(text)
                if self.closed:
                    return
            if not self.listening:
                continue  # said over the greeting: not a turn (but checked for voicemail above)
            if text:
                self._quiet_since, self._checked_in = time.monotonic(), False
            if text and self.speaking():
                if interrupts(text):
                    # The person talked over the agent: stop, keep only what they heard, drop the rest of the reply.
                    await self.barge_in()
                    self._drop = self._owed
                    await self._relay_q.put({"type": "interrupt", "utteranceUntilInterrupt": " ".join(self.heard)})
                elif r.get("final") and backchannel(text):
                    continue  # "mm-hmm" while the agent talks: an acknowledgement, not a turn
            if text and self._flush_task is not None:
                self._flush_task.cancel()  # still talking
                self._flush_task = None
            if text and r.get("final"):
                self._pending = f"{self._pending} {text}".strip()
                self._flush_task = asyncio.create_task(self._flush_later(FLUSH_AFTER))
            if r.get("utterance_end") and self._pending:
                await self._flush()

    # -------------------------------------------------------------- voicemail

    async def _voicemail_check(self, text: str) -> None:
        """The first seconds of the call: a voicemail greeting or a network announcement ends the call at once."""
        if (self.info or {}).get("test") or time.monotonic() - self._started > VOICEMAIL_WINDOW:
            self._vm_done = True
            return
        self._early = f"{self._early} {text}".strip()
        if voicemail_phrase(self._early):
            await self._machine()
        elif len(_words(self._early)) >= VOICEMAIL_AI_MIN_WORDS and self._vm_task is None:
            self._vm_task = self._spawn(self._ask_ai(self._early))

    async def _ask_ai(self, heard: str) -> None:
        verdict = await ai.looks_like_voicemail(heard)
        if verdict:
            await self._machine()
        else:
            self._vm_done = True  # a person (or unsure): carry on

    async def _machine(self) -> None:
        if self._vm_done:
            return
        self._vm_done = True
        log.info("exotel_voicemail_detected", call_id=self.call_id)
        await asyncio.to_thread(_retry, mark_machine, self.call_id)
        if self.speaking():
            await self.barge_in()
        await self.hangup()  # an AI agent never talks to a machine

    # -------------------------------------------------------------- silence

    async def _silence_watch(self) -> None:
        """Quiet on the line after the agent finished: check in once, then say goodbye and hang up."""
        while not self.closed:
            await asyncio.sleep(min(0.5, SILENCE_CHECK / 4))
            busy = (not self.listening or self.speaking() or self._owed or self._pending or self._ending
                    or self._flush_task is not None)
            if busy:
                self._quiet_since = time.monotonic()
                continue
            quiet = time.monotonic() - self._quiet_since
            lang = _lang(self.info)
            if not self._checked_in and quiet >= SILENCE_CHECK:
                self._checked_in = True
                self._say_line(STILL_THERE.get(lang, STILL_THERE["en"]))
            elif self._checked_in and quiet >= SILENCE_END:
                self._ending = True
                line = SILENCE_BYE.get(lang, SILENCE_BYE["en"])
                if self.session is not None:
                    self.session._turn("assistant", line)
                await self._say_and_end(line)
                return

    # -------------------------------------------------------------- fillers

    async def _filler_later(self, turn: int) -> None:
        await asyncio.sleep(FILLER_AFTER)
        if (turn == self._turn_n and not self._reply_started and self._owed and not self._drop
                and not self.speaking() and not self.closed):
            options = FILLERS.get(_lang(self.info), FILLERS["en"])
            self._filler_n += 1
            self.speak(options[(self._filler_n - 1) % len(options)], heard=False)

    async def _flush_later(self, delay: float) -> None:
        await asyncio.sleep(delay)
        self._flush_task = None
        await self._flush()

    async def _flush(self) -> None:
        if self._flush_task is not None:
            self._flush_task.cancel()
            self._flush_task = None
        text, self._pending = self._pending.strip(), ""
        if not text or self.closed:
            return
        if self._vm_task is not None and not self._vm_task.done():
            try:  # don't answer a voicemail greeting while the AI is still deciding what it is
                await asyncio.wait_for(asyncio.shield(self._vm_task), 2.5)
            except Exception:  # noqa: BLE001 - undecided: treat as a person
                log.debug("voicemail_check_slow", call_id=self.call_id)
            if self.closed:
                return
        self._vm_done = True  # the person has taken a turn: the voicemail window is over
        self.heard = []
        self._owed += 1
        self._turn_n += 1
        self._reply_started = False
        self._spawn(self._filler_later(self._turn_n))
        await self._relay_q.put({"type": "prompt", "voicePrompt": text, "last": True})

    async def _from_relay(self, msg: dict) -> None:
        """What the conversation says (Conversation Relay messages) -> speech."""
        t = msg.get("type")
        if t == "text":
            token, last = str(msg.get("token") or ""), bool(msg.get("last", True))
            if self._drop:
                if last:
                    self._drop -= 1
                    self._owed = max(0, self._owed - 1)
                return
            self._tokens += token
            while (m := SENTENCE.match(self._tokens)) is not None:
                self._reply_started = True
                self.speak(m.group(1).strip())
                self._tokens = self._tokens[m.end():]
            if last:
                rest, self._tokens = self._tokens.strip(), ""
                if rest:
                    self._reply_started = True
                    self.speak(rest)
                self._owed = max(0, self._owed - 1)
        elif t == "end":
            self._ending = True
            self._spawn(self._end_after_speech())

    async def _end_after_speech(self, timeout: float = 30) -> None:
        deadline = time.monotonic() + timeout
        while self.speaking() and time.monotonic() < deadline and not self.closed:
            await asyncio.sleep(0.1)
        await self.hangup()

    async def _say_and_end(self, line: str) -> None:
        await self._wait(self.speak(line), 30)
        await self.hangup()

    # -------------------------------------------------------------- message calls

    async def _play_message(self) -> None:
        info = self.info or {}
        for st in info["steps"]:
            if st["kind"] == "play" and st.get("url"):
                pcm = await asyncio.to_thread(recording_pcm, st["url"])
                if pcm is None:
                    log.warning("exotel_recording_unplayable", call_id=self.call_id)
                    continue
                done = self.speak(pcm=pcm)
            else:
                done = self.speak(st.get("text") or "", voice=st.get("voice"))
            await self._wait(done, 600)
        if info.get("prompt"):
            self._prompted = True
            await self._wait(self.speak(info["prompt"]["text"], voice=info["prompt"]["voice"]), 120)

    async def _message(self) -> None:
        info = self.info or {}
        play = asyncio.create_task(self._play_message())
        digits = None
        try:
            while True:
                get = asyncio.create_task(self._digits.get())
                done, _ = await asyncio.wait({play, get}, return_when=asyncio.FIRST_COMPLETED)
                if get in done:
                    d = get.result()
                    if d == rules.OPT_OUT_DIGIT or self._prompted:
                        digits = d
                        break
                    continue  # other keys during the message itself mean nothing
                get.cancel()
                if info.get("prompt"):
                    try:
                        digits = await asyncio.wait_for(self._digits.get(), KEYPRESS_WINDOW)
                    except TimeoutError:
                        digits = None
                break
        finally:
            if not play.done():
                play.cancel()
        if digits:
            if self.speaking():
                await self.barge_in()
            await asyncio.to_thread(_retry, record_keypress, self.call_id, info["attempt"], digits, self.wire.name)
            opted = digits == rules.OPT_OUT_DIGIT and info.get("opt_out", True)
            await self._wait(self.speak(OPT_OUT_BYE if opted else "Goodbye."), 30)
        await self._end_after_speech()
