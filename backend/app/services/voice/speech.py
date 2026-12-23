"""Streaming speech for AI calls: Sarvam speech-to-text and text-to-speech over WebSockets, with the platform's
SARVAM_API_KEY. The customer's provider (Exotel, Plivo, Twilio) only carries the audio; audio both ways here is
raw 16-bit PCM, mono, 8 kHz.

Speech-to-text (realtime): wss://api.sarvam.ai/speech-to-text-realtime/ws?language_code=..&model=saaras:v4
&sample_rate=8000&encoding=linear16. We send binary audio frames (at most 500 ms each; we send about 100 ms);
Sarvam sends {"event": "transcript.partial", "text"} while someone speaks and {"event": "transcript.final", "text"}
when its voice detection decides they finished. {"event": "end"} closes the session.
Text-to-speech: wss://api.sarvam.ai/text-to-speech/ws?model=bulbul:v3&send_completion_event=true. We send a
config message (language, speaker, 8 kHz linear16), the text and a flush; Sarvam sends {"type": "audio",
"data": {"audio": "<base64>"}} chunks, then {"type": "event", "data": {"event_type": "final"}}.

Docs: https://docs.sarvam.ai/api/api-guides-tutorials/speech-to-text/realtime-streaming and
https://docs.sarvam.ai/api-reference-docs/text-to-speech/stream
"""
import base64
import json
from collections.abc import AsyncIterator
from urllib.parse import urlencode

from app.core.config import settings
from app.core.logging import get_logger

log = get_logger(__name__)
STT_URL = "wss://api.sarvam.ai/speech-to-text-realtime/ws"
TTS_URL = "wss://api.sarvam.ai/text-to-speech/ws"
RATE = 8000
CHUNK = RATE * 2 // 10  # 100 ms of 16-bit mono audio per frame sent to speech-to-text

# Our agent languages -> Sarvam's. US English is understood and spoken by Sarvam's English (India) models; Spanish
# and Arabic aren't offered by Sarvam, so agents in them can't take live calls (see supported()).
LANGUAGES = {"en-IN": "en-IN", "hi-IN": "hi-IN", "ta-IN": "ta-IN", "te-IN": "te-IN", "en-US": "en-IN"}

# bulbul:v3 speakers by gender (any speaker speaks every supported language).
SPEAKERS = {"female": "ritu", "male": "shubh"}


def supported(language: str | None) -> bool:
    """Whether live calls can be held in this language."""
    return (language or "en-IN") in LANGUAGES


def voice_for(language: str | None, gender: str | None) -> str:
    """The voice a call speaks with, as "speaker:language" (what TextToSpeech.synthesize expects)."""
    g = gender if gender in SPEAKERS else "female"
    return f"{SPEAKERS[g]}:{LANGUAGES.get(language or 'en-IN', 'en-IN')}"


def _headers() -> dict:
    return {"api-subscription-key": settings.SARVAM_API_KEY or ""}


def strip_wav_header(pcm: bytes) -> bytes:
    """linear16 should come back as raw PCM; drop a RIFF/WAV header if one is there anyway."""
    if pcm[:4] == b"RIFF" and b"data" in pcm[:256]:
        i = pcm.index(b"data", 0, 256)
        return pcm[i + 8:]
    return pcm


class SpeechToText:
    """One recognition stream for one call."""

    def __init__(self, language: str):
        self.language = LANGUAGES.get(language, "en-IN")
        self._ws = None
        self._buf = b""

    async def connect(self) -> None:
        from websockets.asyncio.client import connect

        q = {"language_code": self.language, "model": settings.SARVAM_STT_MODEL, "sample_rate": RATE,
             "encoding": "linear16", "stream_type": "fast", "endpointing": "vad",
             "silence_duration_ms": settings.SARVAM_STT_SILENCE_MS}
        self._ws = await connect(f"{STT_URL}?{urlencode(q)}", additional_headers=_headers(), open_timeout=5,
                                 max_size=2**20)

    async def send(self, pcm: bytes) -> None:
        if self._ws is None:
            return
        self._buf += pcm
        while len(self._buf) >= CHUNK:
            frame, self._buf = self._buf[:CHUNK], self._buf[CHUNK:]
            await self._ws.send(frame)

    async def results(self) -> AsyncIterator[dict]:
        """{"text", "final", "utterance_end"} per transcript, until the stream closes."""
        if self._ws is None:
            return
        async for raw in self._ws:
            if not isinstance(raw, str):
                continue
            try:
                m = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(m, dict):
                continue
            event = m.get("event") or m.get("type")
            if event == "error":
                log.warning("stt_error", code=str(m.get("code"))[:40], error=str(m.get("message"))[:300])
                if m.get("is_fatal", True):
                    return
                continue
            if event == "transcript.partial":
                yield {"text": str(m.get("text") or "").strip(), "final": False, "utterance_end": False}
            elif event == "transcript.final":
                # Sarvam's voice detection ends the utterance with its final transcript.
                yield {"text": str(m.get("text") or "").strip(), "final": True, "utterance_end": True}
            elif event == "session.end":
                return

    async def close(self) -> None:
        if self._ws is not None:
            try:
                if self._buf:
                    await self._ws.send(self._buf)
                await self._ws.send(json.dumps({"event": "end"}))
                await self._ws.close()
            except Exception:  # noqa: BLE001 - already closed
                log.debug("stt_close_failed")
            self._ws, self._buf = None, b""


class TextToSpeech:
    """Text -> 8 kHz PCM, one short WebSocket per sentence."""

    async def synthesize(self, text: str, voice: str) -> AsyncIterator[bytes]:
        from websockets.asyncio.client import connect

        speaker, _, language = voice.partition(":")
        q = {"model": settings.SARVAM_TTS_MODEL, "send_completion_event": "true"}
        config = {"language_code": language or "en-IN", "speaker": speaker or SPEAKERS["female"],
                  "speech_sample_rate": RATE, "output_audio_codec": "linear16", "enable_preprocessing": True,
                  "min_buffer_size": 30}
        async with connect(f"{TTS_URL}?{urlencode(q)}", additional_headers=_headers(), open_timeout=5,
                           max_size=2**22) as ws:
            await ws.send(json.dumps({"type": "config", "data": config}))
            await ws.send(json.dumps({"type": "text", "data": {"text": text[:2500]}}))
            await ws.send(json.dumps({"type": "flush"}))
            first = True
            async for raw in ws:
                try:
                    m = json.loads(raw)
                except (ValueError, TypeError):
                    continue
                if not isinstance(m, dict):
                    continue
                data = m.get("data") if isinstance(m.get("data"), dict) else {}
                if m.get("type") == "error":
                    log.warning("tts_error", code=str(data.get("code"))[:40], error=str(data.get("message"))[:300])
                    return
                if m.get("type") == "audio" and data.get("audio"):
                    pcm = base64.b64decode(data["audio"])
                    yield strip_wav_header(pcm) if first else pcm
                    first = False
                if data.get("event_type") == "final":
                    return
