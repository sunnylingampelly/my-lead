"""The message format of each provider's bidirectional audio stream, so one bridge (exotel_stream.StreamBridge)
runs calls on Exotel, Twilio and Plivo alike. Inside the bridge audio is always 16-bit linear PCM, mono, 8 kHz.

* Exotel (Connect Voice AI / Voicebot): base64 PCM; events start, media, dtmf, mark, stop; we send media, mark,
  clear and stop (which ends the call).
* Twilio (Media Streams): base64 μ-law; events start, media, dtmf, mark, stop; we send media, mark and clear.
  Closing the socket ends <Connect><Stream>, and so the call.
* Plivo (Audio Streams): base64 μ-law; events start, media, dtmf, playedStream (our checkpoint has played), stop;
  we send playAudio, checkpoint and clearAudio. Closing the socket ends the call.
* Vobiz (numbers bought in Lead Orbit): Plivo's format; ending sends a stop event before the socket closes.

The idea of one handler per provider over a shared conversation comes from Bolna (github.com/bolna-ai/bolna, MIT).
"""
import base64
from dataclasses import dataclass

from app.providers.voice.codec import pcm_to_ulaw, ulaw_to_pcm


@dataclass
class Event:
    kind: str  # start|media|dtmf|mark|stop|other
    sid: str = ""
    call_sid: str = ""
    pcm: bytes = b""
    digit: str = ""
    name: str = ""
    params: dict | None = None  # start: what the provider tells us about the call (from, to, custom parameters)


def _b64(payload) -> bytes:
    try:
        return base64.b64decode(payload or "")
    except (ValueError, TypeError):
        return b""


class ExotelWire:
    name = "exotel"

    def parse(self, msg: dict) -> Event:
        ev = msg.get("event")
        if ev == "start":
            start = msg.get("start") or {}
            return Event("start", sid=str(msg.get("stream_sid") or start.get("stream_sid") or ""),
                         call_sid=str(start.get("call_sid") or ""),
                         params={"from": start.get("from"), "to": start.get("to"),
                                 **(start.get("custom_parameters") or {})})
        if ev == "media":
            return Event("media", pcm=_b64((msg.get("media") or {}).get("payload")))
        if ev == "dtmf":
            return Event("dtmf", digit=str((msg.get("dtmf") or {}).get("digit") or "")[:1])
        if ev == "mark":
            return Event("mark", name=str((msg.get("mark") or {}).get("name") or ""))
        if ev == "stop":
            return Event("stop")
        return Event("other")

    def media(self, sid: str, pcm: bytes) -> dict:
        return {"event": "media", "stream_sid": sid, "media": {"payload": base64.b64encode(pcm).decode()}}

    def mark(self, sid: str, name: str) -> dict:
        return {"event": "mark", "stream_sid": sid, "mark": {"name": name}}

    def clear(self, sid: str) -> dict:
        return {"event": "clear", "stream_sid": sid}

    def stop(self, sid: str) -> dict | None:
        return {"event": "stop", "stream_sid": sid}


class TwilioWire:
    name = "twilio"

    def parse(self, msg: dict) -> Event:
        ev = msg.get("event")
        if ev == "start":
            start = msg.get("start") or {}
            return Event("start", sid=str(msg.get("streamSid") or start.get("streamSid") or ""),
                         call_sid=str(start.get("callSid") or ""), params=dict(start.get("customParameters") or {}))
        if ev == "media":
            media = msg.get("media") or {}
            if media.get("track") not in (None, "inbound"):
                return Event("other")
            return Event("media", pcm=ulaw_to_pcm(_b64(media.get("payload"))))
        if ev == "dtmf":
            return Event("dtmf", digit=str((msg.get("dtmf") or {}).get("digit") or "")[:1])
        if ev == "mark":
            return Event("mark", name=str((msg.get("mark") or {}).get("name") or ""))
        if ev == "stop":
            return Event("stop")
        return Event("other")

    def media(self, sid: str, pcm: bytes) -> dict:
        return {"event": "media", "streamSid": sid, "media": {"payload": base64.b64encode(pcm_to_ulaw(pcm)).decode()}}

    def mark(self, sid: str, name: str) -> dict:
        return {"event": "mark", "streamSid": sid, "mark": {"name": name}}

    def clear(self, sid: str) -> dict:
        return {"event": "clear", "streamSid": sid}

    def stop(self, sid: str) -> dict | None:
        return None  # closing the socket ends the call


class PlivoWire:
    name = "plivo"

    def parse(self, msg: dict) -> Event:
        ev = msg.get("event")
        if ev == "start":
            start = msg.get("start") or {}
            return Event("start", sid=str(start.get("streamId") or msg.get("streamId") or ""),
                         call_sid=str(start.get("callId") or ""), params=dict(msg.get("extra_headers") or {}))
        if ev == "media":
            media = msg.get("media") or {}
            if media.get("track") not in (None, "inbound"):
                return Event("other")
            return Event("media", pcm=ulaw_to_pcm(_b64(media.get("payload"))))
        if ev == "dtmf":
            return Event("dtmf", digit=str((msg.get("dtmf") or {}).get("digit") or msg.get("digit") or "")[:1])
        if ev == "playedStream":
            return Event("mark", name=str(msg.get("name") or ""))
        if ev == "stop":
            return Event("stop")
        return Event("other")

    def media(self, sid: str, pcm: bytes) -> dict:
        return {"event": "playAudio", "media": {"contentType": "audio/x-mulaw", "sampleRate": 8000,
                                                "payload": base64.b64encode(pcm_to_ulaw(pcm)).decode()}}

    def mark(self, sid: str, name: str) -> dict:
        return {"event": "checkpoint", "streamId": sid, "name": name}

    def clear(self, sid: str) -> dict:
        return {"event": "clearAudio", "streamId": sid}

    def stop(self, sid: str) -> dict | None:
        return None  # closing the socket ends the call


class VobizWire(PlivoWire):
    name = "vobiz"

    def stop(self, sid: str) -> dict | None:
        return {"event": "stop", "streamId": sid}


WIRES = {"exotel": ExotelWire(), "twilio": TwilioWire(), "plivo": PlivoWire(), "vobiz": VobizWire()}


def for_provider(provider: str) -> ExotelWire | TwilioWire | PlivoWire:
    return WIRES[provider]
