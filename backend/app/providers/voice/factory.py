"""Choose the voice provider for a call: the business's own connected account (Exotel, Plivo or Twilio) behind the
number the call comes from; simulation unless the platform is explicitly live (VOICE_MODE / COMMUNICATION_MODE)."""
from app.core.config import settings
from app.providers.voice.base import CallResult, OutboundCall, VoiceProvider
from app.providers.voice.simulation import SimulationVoiceProvider

LIVE_PROVIDERS = ("exotel", "plivo", "twilio", "vobiz")  # vobiz: numbers bought in Lead Orbit


def speech_missing() -> str | None:
    """Lead Orbit does the speech on every live call (the provider only carries the audio)."""
    if not settings.SARVAM_API_KEY:
        return "Speech-to-text and text-to-speech aren't configured (SARVAM_API_KEY)"
    return None


class _Unavailable(VoiceProvider):
    """Live, but the number's provider account is gone or failing: the call fails instead of being faked."""

    def __init__(self, name: str):
        self.name = name

    def place(self, call: OutboundCall) -> CallResult:
        return CallResult(accepted=False, provider=self.name, error_code="PROVIDER_DISCONNECTED",
                          error_message="Your phone provider account is disconnected or its details stopped working")


def provider_for(db, caller) -> tuple[VoiceProvider, str]:
    """caller: a services.voice.numbers.Caller. Simulation for a simulated number, or whenever calls aren't live."""
    if not settings.voice_live or caller is None or caller.provider not in LIVE_PROVIDERS or not caller.connection_id:
        return SimulationVoiceProvider(), "simulation"
    from app.models.voice import VoiceConnection
    from app.services.voice.connections import client_for

    conn = db.get(VoiceConnection, caller.connection_id)
    if conn is None or conn.status != "active":
        return _Unavailable(caller.provider), caller.provider
    return client_for(conn), conn.provider
