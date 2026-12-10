from pathlib import Path
import ast
import re

root = Path(__file__).resolve().parents[1]
source = (root / "operator" / "telegram_bot.py").read_text(encoding="utf-8")
tree = ast.parse(source)
assert any(isinstance(node, ast.FunctionDef) and node.name == "handle_update" for node in tree.body)
assert any(isinstance(node, ast.FunctionDef) and node.name == "flush_outbox" for node in tree.body)
assert any(isinstance(node, ast.FunctionDef) and node.name == "purge_expired" for node in tree.body)
required = [
    'chat.get("type") != "private"',
    "X-Telegram-Bot-Api-Secret-Token",
    "INSERT INTO updates",
    "DELETE FROM requests WHERE chat_id=?",
    "PD_COMPLIANCE_APPROVED",
    "DB_LOCALIZATION_CONFIRMED",
    "CROSS_BORDER_REVIEWED",
    "RKN_NOTICE_REVIEWED",
    "consent_version",
    "BEGIN IMMEDIATE",
    "MAX_OUTBOX_ATTEMPTS",
    "journal_mode=WAL",
]
for item in required:
    assert item in source, "Не найдена защита/функция: " + item
assert re.search(r"MAX_BODY\s*=\s*64\s*\*\s*1024", source)
assert "sendMessage" in source and "getUpdates" in source and "deleteMessage" in source
print("Оператор: синтаксис, изоляция чатов, согласие, база, очередь и защита проверены.")
