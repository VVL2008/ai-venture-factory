"""Нейтральный слой платежей. Провайдерская подпись и формат должны быть адаптированы."""
from __future__ import annotations
import hashlib
import hmac
import json
import time
from dataclasses import dataclass

class PaymentRejected(ValueError):
    pass

@dataclass(frozen=True)
class PaymentEvent:
    event_id: str
    order_id: int
    amount_kopecks: int
    currency: str
    status: str

def verify_hmac_webhook(raw_body: bytes, signature: str, secret: str, timestamp: str, tolerance_seconds: int = 300, now: int | None = None) -> bool:
    if not raw_body or not secret or not timestamp or not signature:
        return False
    try:
        stamp = int(timestamp)
    except ValueError:
        return False
    current = int(time.time()) if now is None else now
    if abs(current - stamp) > tolerance_seconds:
        return False
    signed = timestamp.encode("ascii") + b"." + raw_body
    expected = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    supplied = signature.removeprefix("sha256=")
    return hmac.compare_digest(expected, supplied)

def parse_payment_event(raw_body: bytes) -> PaymentEvent:
    try:
        value = json.loads(raw_body.decode("utf-8"))
        event = PaymentEvent(
            event_id=str(value["event_id"]),
            order_id=int(value["order_id"]),
            amount_kopecks=int(value["amount_kopecks"]),
            currency=str(value["currency"]),
            status=str(value["status"]),
        )
    except (UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError, ValueError):
        raise PaymentRejected("Некорректное событие оплаты.") from None
    if not event.event_id or event.order_id <= 0 or event.amount_kopecks <= 0:
        raise PaymentRejected("Некорректные реквизиты платежа.")
    if event.currency != "RUB" or event.status != "succeeded":
        raise PaymentRejected("Платёж не подтверждён как успешный в RUB.")
    return event

def validate_payment_for_order(event: PaymentEvent, expected_order_id: int, expected_amount_kopecks: int) -> None:
    if event.order_id != expected_order_id or event.amount_kopecks != expected_amount_kopecks:
        raise PaymentRejected("Платёж не совпадает с заказом или ожидаемой суммой.")

class PaymentProvider:
    """Реализация создаётся отдельно для выбранного провайдера после договора и проверки."""
    def create_checkout(self, order_id: int, amount_kopecks: int, description: str, return_url: str) -> dict:
        from feature_flags import FeatureFlags
        FeatureFlags.from_env().require("payments")
        raise NotImplementedError("Сначала выберите и подключите платёжного провайдера.")
