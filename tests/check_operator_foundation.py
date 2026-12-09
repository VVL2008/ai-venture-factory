from pathlib import Path
import ast
root=Path(__file__).resolve().parents[1]
src=(root/"operator"/"telegram_bot.py").read_text(encoding="utf-8")
ast.parse(src)
for required in ['chat.get("type")!="private"','X-Telegram-Bot-Api-Secret-Token','MAX_BODY=64*1024','DELETE FROM requests WHERE chat_id=?','INSERT INTO updates']:
 assert required in src, "Не найдена защита: "+required
print("Каркас Telegram-оператора: синтаксис и базовые защиты проверены.")
