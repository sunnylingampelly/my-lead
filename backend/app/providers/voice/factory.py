"""Choose the voice provider for a caller ID. Telnyx is the only live provider; simulation unless the platform
is explicitly live (VOICE_MODE / COMMUNICATION_MODE)."""
from app.core.config import settings
from app.providers.voice.base import VoiceProvider
from app.providers.voice.simulation import SimulationVoiceProvider


def live_credentials_missing(provider: str) -> str | None:
    if provider != "telnyx":
        return "Telnyx is the only voice provider"
    if not (settings.TELNYX_API_KEY and settings.TELNYX_CONNECTION_ID):
        return "Telnyx API key or Call Control application (TELNYX_CONNECTION_ID) is not configured"
    return None


def provider_for(caller_provider: str | None) -> tuple[VoiceProvider, str]:
    if not settings.voice_live or caller_provider != "telnyx" or live_credentials_missing("telnyx"):
        return SimulationVoiceProvider(), "simulation"
    from app.services.voice.telnyx_flow import client

    return client(), "telnyx"
