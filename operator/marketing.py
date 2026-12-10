"""Проверка разрешений на сервисные и рекламные сообщения."""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, timezone

@dataclass(frozen=True)
class MarketingConsent:
    channel: str
    purpose: str
    granted_at: str | None
    revoked_at: str | None = None

def can_send_marketing(consent: MarketingConsent, channel: str, now: datetime | None = None) -> bool:
    if consent.channel != channel or consent.purpose != "marketing":
        return False
    if not consent.granted_at or consent.revoked_at:
        return False
    try:
        granted = datetime.fromisoformat(consent.granted_at.replace("Z", "+00:00"))
    except ValueError:
        return False
    current = now or datetime.now(timezone.utc)
    if granted.tzinfo is None:
        return False
    return granted <= current

def require_marketing_consent(consent: MarketingConsent, channel: str) -> None:
    from feature_flags import FeatureFlags
    FeatureFlags.from_env().require("marketing")
    if not can_send_marketing(consent, channel):
        raise PermissionError("Нет действующего предварительного согласия на рекламные сообщения в этом канале.")
