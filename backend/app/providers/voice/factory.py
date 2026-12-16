"""Choose the voice provider for a caller ID: the provider of the pool number (Telnyx for the US, Exotel for India);
simulation unless the platform is explicitly live (VOICE_MODE / COMMUNICATION_MODE)."""
from app.core.config import settings
from app.providers.voice.base import VoiceProvider
from app.providers.voice.simulation import SimulationVoiceProvider

LIVE_PROVIDERS = ("telnyx", "exotel")


def live_credentials_missing(provider: str) -> str | None:
    if provider == "telnyx":
        if not (settings.TELNYX_API_KEY and settings.TELNYX_CONNECTION_ID):
            return "Telnyx API key or Call Control application (TELNYX_CONNECTION_ID) is not configured"
        return None
    if provider == "exotel":
        if not (settings.EXOTEL_API_KEY and settings.EXOTEL_API_TOKEN and settings.EXOTEL_ACCOUNT_SID):
            return "Exotel API key, API token or account SID is not configured"
        if not settings.TELNYX_API_KEY:
            return "Exotel calls need TELNYX_API_KEY for speech-to-text and text-to-speech"
        if settings.ENVIRONMENT == "production" and not settings.EXOTEL_WEBHOOK_SECRET:
            return "EXOTEL_WEBHOOK_SECRET is not set"
        return None
    return "Unknown voice provider"


def provider_for(caller_provider: str | None) -> tuple[VoiceProvider, str]:
    if not settings.voice_live or caller_provider not in LIVE_PROVIDERS or live_credentials_missing(caller_provider):
        return SimulationVoiceProvider(), "simulation"
    if caller_provider == "exotel":
        from app.providers.voice.exotel import ExotelVoiceProvider

        return ExotelVoiceProvider(settings.EXOTEL_API_KEY or "", settings.EXOTEL_API_TOKEN or "",
                                   settings.EXOTEL_ACCOUNT_SID or "", settings.EXOTEL_SUBDOMAIN), "exotel"
    from app.services.voice.telnyx_flow import client

    return client(), "telnyx"
