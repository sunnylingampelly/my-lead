"""Streaming speech for calls whose provider only carries audio (Exotel): Telnyx speech-to-text and text-to-speech
over WebSockets, with the platform's TELNYX_API_KEY. Audio both ways is raw 16-bit PCM, mono, 8 kHz.

Speech-to-text: wss://api.telnyx.com/v2/speech-to-text/transcription. We send binary audio frames; Telnyx sends
{"type": "transcript", "transcript", "is_final"} and, for Deepgram, {"is_final": true, "utterance_end": true}.
Text-to-speech: wss://api.telnyx.com/v2/text-to-speech/speech. We send {"text": " "} (handshake), the text and
{"text": ""} (flush and close); Telnyx sends {"audio": "<base64>", "isFinal": false} chunks, then isFinal true.

Docs: https://developers.telnyx.com/docs/tts-stt/stt-websocket-streaming and
https://developers.telnyx.com/docs/tts-stt/tts-websocket-streaming
"""
import base64
import json
from collections.abc import AsyncIterator
from urllib.parse import urlencode

from app.core.config import settings
from app.core.logging import get_logger

log = get_logger(__name__)
STT_URL = "wss://api.telnyx.com/v2/speech-to-text/transcription"
TTS_URL = "wss://api.telnyx.com/v2/text-to-speech/speech"
RATE = 8000
# Our language codes -> what the speech-to-text engine (Deepgram nova-3) expects.
STT_LANGUAGES = {"en-IN": "en-IN", "hi-IN": "hi", "ta-IN": "ta", "te-IN": "te", "en-US": "en-US", "es-US": "es",
                 "ar-AE": "ar"}


def _headers() -> dict:
    return {"Authorization": f"Bearer {settings.TELNYX_API_KEY or ''}"}


def strip_wav_header(pcm: bytes) -> bytes:
    """linear16 should come back as raw PCM; drop a RIFF/WAV header if one is there anyway."""
    if pcm[:4] == b"RIFF" and b"data" in pcm[:256]:
        i = pcm.index(b"data", 0, 256)
        return pcm[i + 8:]
    return pcm


class TelnyxSpeechToText:
    """One recognition stream for one call."""

    def __init__(self, language: str):
        self.language = STT_LANGUAGES.get(language, language)
        self._ws = None

    async def connect(self) -> None:
        from websockets.asyncio.client import connect

        q = {"transcription_engine": settings.VOICE_STT_ENGINE, "model": settings.VOICE_STT_MODEL,
             "input_format": "linear16", "sample_rate": RATE, "language": self.language,
             "interim_results": "true", "endpointing": 300}
        self._ws = await connect(f"{STT_URL}?{urlencode(q)}", additional_headers=_headers(), open_timeout=5,
                                 max_size=2**20)

    async def send(self, pcm: bytes) -> None:
        if self._ws is not None:
            await self._ws.send(pcm)

    async def results(self) -> AsyncIterator[dict]:
        """{"text", "final", "utterance_end"} per message, until the stream closes."""
        if self._ws is None:
            return
        async for raw in self._ws:
            try:
                m = json.loads(raw)
            except (ValueError, TypeError):
                continue
            if not isinstance(m, dict):
                continue
            if m.get("errors") or m.get("type") == "error":
                log.warning("stt_error", error=str(m.get("errors") or m.get("error"))[:300])
                continue
            yield {"text": str(m.get("transcript") or "").strip(), "final": bool(m.get("is_final")),
                   "utterance_end": bool(m.get("utterance_end"))}

    async def close(self) -> None:
        if self._ws is not None:
            try:
                await self._ws.send(json.dumps({"type": "CloseStream"}))
                await self._ws.close()
            except Exception:  # noqa: BLE001 - already closed
                log.debug("stt_close_failed")
            self._ws = None


class TelnyxTextToSpeech:
    """Text -> 8 kHz PCM, one short WebSocket per sentence (settings are fixed per connection)."""

    async def synthesize(self, text: str, voice: str) -> AsyncIterator[bytes]:
        from websockets.asyncio.client import connect

        q = {"voice": voice, "audio_format": "linear16", "sample_rate": RATE}
        async with connect(f"{TTS_URL}?{urlencode(q)}", additional_headers=_headers(), open_timeout=5,
                           max_size=2**22) as ws:
            await ws.send(json.dumps({"text": " "}))
            await ws.send(json.dumps({"text": text}))
            await ws.send(json.dumps({"text": ""}))
            first = True
            async for raw in ws:
                try:
                    m = json.loads(raw)
                except (ValueError, TypeError):
                    continue
                if not isinstance(m, dict):
                    continue
                if m.get("error"):
                    log.warning("tts_error", error=str(m["error"])[:300])
                    return
                if m.get("audio"):
                    pcm = base64.b64decode(m["audio"])
                    yield strip_wav_header(pcm) if first else pcm
                    first = False
                if m.get("isFinal"):
                    return
