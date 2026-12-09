"""Однократная регистрация Telegram webhook после развёртывания сервиса."""
import json, os
from urllib.request import Request, urlopen

token=os.environ.get("TELEGRAM_BOT_TOKEN","")
secret=os.environ.get("TELEGRAM_WEBHOOK_SECRET","")
base=os.environ.get("PUBLIC_BASE_URL","").rstrip("/")
if not token or not secret or not base.startswith("https://"):
    raise SystemExit("Задайте TELEGRAM_BOT_TOKEN, TELEGRAM_WEBHOOK_SECRET и HTTPS PUBLIC_BASE_URL")
payload={"url":base+"/telegram/webhook/"+secret,
         "secret_token":secret,"allowed_updates":["message"],
         "drop_pending_updates":False}
req=Request("https://api.telegram.org/bot"+token+"/setWebhook",
 data=json.dumps(payload).encode(),
 headers={"Content-Type":"application/json"},method="POST")
with urlopen(req,timeout=20) as response:
    result=json.loads(response.read().decode())
if not result.get("ok"):
    raise SystemExit("Telegram не подтвердил установку webhook")
print("Webhook установлен. Секреты не выводятся.")
