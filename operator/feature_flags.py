"""Безопасные выключатели интеграций. Все внешние действия закрыты по умолчанию."""
from __future__ import annotations
import os
from dataclasses import dataclass

class FeatureDisabled(RuntimeError):
    pass

def _enabled(name: str) -> bool:
    return os.environ.get(name, "0").strip() == "1"

@dataclass(frozen=True)
class FeatureFlags:
    file_intake: bool = False
    file_storage_reviewed: bool = False
    antivirus_reviewed: bool = False
    ai: bool = False
    ai_data_transfer_reviewed: bool = False
    payments: bool = False
    payment_provider_reviewed: bool = False
    tax_partner: bool = False
    tax_partner_authorized: bool = False
    marketing: bool = False

    @classmethod
    def from_env(cls) -> "FeatureFlags":
        return cls(
            file_intake=_enabled("FILE_INTAKE_ENABLED"),
            file_storage_reviewed=_enabled("PD_FILE_STORAGE_REVIEWED"),
            antivirus_reviewed=_enabled("FILE_ANTIVIRUS_REVIEWED"),
            ai=_enabled("AI_ENABLED"),
            ai_data_transfer_reviewed=_enabled("AI_DATA_TRANSFER_REVIEWED"),
            payments=_enabled("PAYMENTS_ENABLED"),
            payment_provider_reviewed=_enabled("PAYMENT_PROVIDER_REVIEWED"),
            tax_partner=_enabled("TAX_PARTNER_ENABLED"),
            tax_partner_authorized=_enabled("TAX_PARTNER_AUTHORIZED"),
            marketing=_enabled("MARKETING_ENABLED"),
        )

    def require(self, feature: str) -> None:
        checks = {
            "files": self.file_intake and self.file_storage_reviewed and self.antivirus_reviewed,
            "ai": self.ai and self.ai_data_transfer_reviewed,
            "payments": self.payments and self.payment_provider_reviewed,
            "tax": self.tax_partner and self.tax_partner_authorized,
            "marketing": self.marketing,
        }
        if feature not in checks:
            raise ValueError("Неизвестная функция: " + feature)
        if not checks[feature]:
            raise FeatureDisabled("Функция отключена: " + feature + ". Сначала завершите проверку и настройку.")
