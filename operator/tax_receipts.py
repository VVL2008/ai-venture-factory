"""Адаптер чеков НПД. Нужен официальный партнёр ФНС и разрешение самозанятого."""
from __future__ import annotations
from dataclasses import dataclass
from feature_flags import FeatureFlags, FeatureDisabled

@dataclass(frozen=True)
class ReceiptRequest:
    order_id: int
    amount_kopecks: int
    service_name: str
    buyer_type: str
    buyer_inn: str | None = None
    buyer_contact: str | None = None

def validate_receipt_request(item: ReceiptRequest) -> None:
    if item.order_id <= 0 or item.amount_kopecks <= 0:
        raise ValueError("Номер заказа и сумма должны быть положительными.")
    if item.buyer_type not in ("individual", "company", "entrepreneur"):
        raise ValueError("Неизвестный тип покупателя.")
    if item.buyer_type in ("company", "entrepreneur") and not (item.buyer_inn or "").strip():
        raise ValueError("Для организации или ИП нужен ИНН покупателя.")
    if not item.service_name.strip() or len(item.service_name) > 200:
        raise ValueError("Некорректное наименование услуги.")

class TaxPartner:
    def issue_receipt(self, item: ReceiptRequest) -> dict:
        FeatureFlags.from_env().require("tax")
        validate_receipt_request(item)
        raise NotImplementedError("Подключите официального партнёра ФНС и его документированный API.")
