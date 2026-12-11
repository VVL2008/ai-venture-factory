#!/usr/bin/env python3
"""Безопасный Telegram-оператор КаталогПрофи. Стандартная библиотека Python."""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import sqlite3
import sys
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

VERSION = "2.1.0"
BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
WEBHOOK_SECRET = os.environ.get("TELEGRAM_WEBHOOK_SECRET", "").strip()
DB_PATH = Path(os.environ.get("OPERATOR_DB_PATH", "operator-data/operator.sqlite3")).expanduser()
BOT_MODE = os.environ.get("BOT_MODE", "polling").strip().lower()
OWNER_CHAT_ID = os.environ.get("OWNER_CHAT_ID", "").strip()
PORT = int(os.environ.get("PORT", "8080"))
MAX_BODY = 64 * 1024
MAX_TEXT = 1500
MAX_OUTBOX_ATTEMPTS = 8

# Зафиксированный владельцем продуктовый пакет. Изменяется только отдельным релизом.
CATALOG_PRICE = 900
CATALOG_MAX_ITEMS = 500
CATALOG_DEADLINE_WORKDAYS = 2

PRIVACY_URL = os.environ.get("PRIVACY_URL", "").strip()
POLICY_VERSION = os.environ.get("PD_POLICY_VERSION", "").strip()
PD_COMPLIANCE_APPROVED = os.environ.get("PD_COMPLIANCE_APPROVED", "0") == "1"
DB_LOCALIZATION_CONFIRMED = os.environ.get("PD_DB_LOCALIZATION_CONFIRMED", "0") == "1"
CROSS_BORDER_REVIEWED = os.environ.get("PD_CROSS_BORDER_REVIEWED", "0") == "1"
RKN_NOTICE_REVIEWED = os.environ.get("PD_RKN_NOTICE_REVIEWED", "0") == "1"
RETENTION_DAYS = int(os.environ.get("PD_RETENTION_DAYS", "0") or "0")

MENU = [
    ["Услуга и тариф", "Оставить заявку"],
    ["Задать вопрос", "Мои заявки"],
    ["Запросить счёт", "Удалить мои данные"],
]
VOLUME_OPTIONS = [["До 300", "301–500"], ["501–1000", "Более 1000"], ["Не знаю"]]
PROBLEM_OPTIONS = [["Дубли и артикулы", "Ошибки цен"], ["Похожие товары", "Полная проверка"]]
FREQUENCY_OPTIONS = [["Разово", "Еженедельно"], ["Ежемесячно", "По необходимости"]]
PENDING_CONSENTS: dict[int, str] = {}
PUBLIC_QUESTION_MODE: set[int] = set()
BACKUP_REQUESTS: set[int] = set()
RATE_LIMIT: dict[int, list[float]] = {}
STOP_EVENT = threading.Event()


def intake_is_enabled() -> bool:
    parts = urlsplit(PRIVACY_URL)
    return bool(
        PD_COMPLIANCE_APPROVED
        and DB_LOCALIZATION_CONFIRMED
        and CROSS_BORDER_REVIEWED
        and RKN_NOTICE_REVIEWED
        and RETENTION_DAYS > 0
        and POLICY_VERSION
        and parts.scheme == "https"
        and parts.netloc
        and OWNER_CHAT_ID.isdigit()
    )


def consent_text() -> str:
    return (
        "До продолжения ознакомьтесь с политикой обработки данных: " + PRIVACY_URL
        + "\nДля ответа на ваш запрос и подготовки предложения бот обработает ваш Telegram ID "
        "и только те сведения, которые вы введёте в анкете: имя/название компании, размер каталога, "
        "тип задачи и частоту обновления. Не отправляйте файлы, данные покупателей, пароли, "
        "платёжные реквизиты или специальные категории данных. "
        "Срок хранения указан в политике. Согласие можно отозвать командой «Удалить мои данные»."
        "\nПодтверждаете отдельное согласие на эту обработку?"
    )


def connect_db(path: Path | str = DB_PATH) -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        path.parent.chmod(0o700)
    except OSError:
        pass
    db = sqlite3.connect(path, timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=FULL")
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA busy_timeout=30000")
    db.executescript("""
    CREATE TABLE IF NOT EXISTS schema_meta (
      key TEXT PRIMARY KEY, value TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS updates (
      update_id INTEGER PRIMARY KEY, created_at INTEGER NOT NULL
    );
    CREATE TABLE IF NOT EXISTS clients (
      chat_id INTEGER PRIMARY KEY,
      state TEXT NOT NULL DEFAULT 'idle',
      consent_at INTEGER,
      name TEXT,
      company TEXT,
      volume TEXT,
      problem TEXT,
      frequency TEXT,
      consent_version TEXT,
      consent_text TEXT,
      created_at INTEGER NOT NULL,
      updated_at INTEGER NOT NULL
    );
    CREATE TABLE IF NOT EXISTS requests (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      chat_id INTEGER NOT NULL,
      kind TEXT NOT NULL DEFAULT 'catalog',
      name TEXT,
      company TEXT,
      volume TEXT,
      problem TEXT,
      frequency TEXT,
      status TEXT NOT NULL DEFAULT 'new',
      consent_version TEXT,
      consent_at INTEGER,
      created_at INTEGER NOT NULL,
      updated_at INTEGER NOT NULL
    );
    CREATE TABLE IF NOT EXISTS outbox (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      chat_id INTEGER NOT NULL,
      text TEXT NOT NULL,
      keyboard_json TEXT,
      status TEXT NOT NULL DEFAULT 'pending',
      attempts INTEGER NOT NULL DEFAULT 0,
      next_attempt_at INTEGER NOT NULL,
      locked_at INTEGER,
      created_at INTEGER NOT NULL,
      sent_at INTEGER
    );
    CREATE TABLE IF NOT EXISTS audit (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      request_id INTEGER,
      action TEXT NOT NULL,
      old_status TEXT,
      new_status TEXT,
      actor TEXT NOT NULL,
      created_at INTEGER NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_requests_chat ON requests(chat_id, id DESC);
    CREATE INDEX IF NOT EXISTS idx_requests_status ON requests(status, id DESC);
    CREATE INDEX IF NOT EXISTS idx_outbox_due ON outbox(status, next_attempt_at, id);
    CREATE INDEX IF NOT EXISTS idx_updates_created ON updates(created_at);
    """)
    # Миграция существующей базы с ранних версий бота.
    migrations = {
        "clients": {
            "company": "TEXT", "consent_version": "TEXT", "consent_text": "TEXT",
        },
        "requests": {
            "kind": "TEXT NOT NULL DEFAULT 'catalog'",
            "company": "TEXT", "consent_version": "TEXT", "consent_at": "INTEGER", "updated_at": "INTEGER NOT NULL DEFAULT 0",
        },
    }
    for table, columns in migrations.items():
        present = {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}
        for column, definition in columns.items():
            if column not in present:
                db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
    db.execute("UPDATE requests SET updated_at=created_at WHERE updated_at=0")
    db.commit()
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return db


def telegram_call(method: str, payload: dict):
    if not BOT_TOKEN:
        raise RuntimeError("Не задан TELEGRAM_BOT_TOKEN")
    request = Request(
        "https://api.telegram.org/bot" + BOT_TOKEN + "/" + method,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=45) as response:
            result = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        # Не выводим тело ответа: оно может содержать чувствительные сведения.
        raise RuntimeError(f"Telegram HTTP {exc.code}") from None
    except (URLError, TimeoutError) as exc:
        raise RuntimeError(f"Временная ошибка сети: {type(exc).__name__}") from None
    if not isinstance(result, dict) or not result.get("ok"):
        raise RuntimeError("Telegram API вернул ошибку")
    return result.get("result")


def queue_message(db: sqlite3.Connection, chat_id: int, text: str, keyboard=None):
    text = str(text)[:4096]
    keyboard_json = json.dumps(keyboard, ensure_ascii=False) if keyboard else None
    now = int(time.time())
    db.execute(
        "INSERT INTO outbox(chat_id,text,keyboard_json,status,attempts,next_attempt_at,created_at) "
        "VALUES(?,?,?,'pending',0,?,?)",
        (chat_id, text, keyboard_json, now, now),
    )


def flush_outbox(db: sqlite3.Connection, limit: int = 20) -> int:
    sent = 0
    now = int(time.time())
    db.execute(
        "UPDATE outbox SET status='pending',locked_at=NULL WHERE status='sending' AND locked_at<?",
        (now - 120,),
    )
    db.commit()
    rows = db.execute(
        "SELECT * FROM outbox WHERE status='pending' AND next_attempt_at<=? ORDER BY id LIMIT ?",
        (now, limit),
    ).fetchall()
    for row in rows:
        claimed = db.execute(
            "UPDATE outbox SET status='sending',locked_at=? WHERE id=? AND status='pending'",
            (int(time.time()), row["id"]),
        )
        db.commit()
        if claimed.rowcount != 1:
            continue
        payload = {"chat_id": row["chat_id"], "text": row["text"]}
        if row["keyboard_json"]:
            payload["reply_markup"] = {
                "keyboard": json.loads(row["keyboard_json"]),
                "resize_keyboard": True,
            }
        try:
            telegram_call("sendMessage", payload)
            # После отправки очищаем содержимое, оставляя только технический факт доставки.
            db.execute(
                "UPDATE outbox SET status='sent',chat_id=0,text='',keyboard_json=NULL,sent_at=?,locked_at=NULL WHERE id=?",
                (int(time.time()), row["id"]),
            )
            db.commit()
            sent += 1
        except Exception as exc:
            attempts = row["attempts"] + 1
            if attempts >= MAX_OUTBOX_ATTEMPTS:
                db.execute(
                    "UPDATE outbox SET status='failed',chat_id=0,text='',keyboard_json=NULL,attempts=?,locked_at=NULL WHERE id=?",
                    (attempts, row["id"]),
                )
            else:
                delay = min(3600, 5 * (2 ** min(attempts, 9)))
                db.execute(
                    "UPDATE outbox SET status='pending',attempts=?,next_attempt_at=?,locked_at=NULL WHERE id=?",
                    (attempts, int(time.time()) + delay, row["id"]),
                )
            db.commit()
            print(f"[оператор] сообщение не доставлено; попытка {attempts}; причина {type(exc).__name__}")
    return sent


def add_audit(db, request_id, action, old_status, new_status, actor):
    db.execute(
        "INSERT INTO audit(request_id,action,old_status,new_status,actor,created_at) VALUES(?,?,?,?,?,?)",
        (request_id, action, old_status, new_status, actor, int(time.time())),
    )


STATUS_LABELS = {
    "standard_quote": "Предварительный расчёт",
    "manual_review": "Нужна ручная оценка",
    "question_new": "Новый вопрос",
    "invoice_requested": "Запрошен счёт",
    "invoice_issued": "Счёт выставлен",
    "paid": "Оплачено",
    "in_progress": "В работе",
    "delivered": "Результат передан",
    "completed": "Завершено",
    "cancelled": "Отменено",
    "answered": "Ответ дан",
}
TRANSITIONS = {
    "invoice_issued": {"invoice_requested"},
    "paid": {"invoice_issued"},
    "in_progress": {"paid"},
    "delivered": {"in_progress"},
    "completed": {"delivered"},
    "cancelled": {"standard_quote", "manual_review", "question_new", "invoice_requested"},
    "answered": {"question_new"},
}


def change_status(db, request_id: int, new_status: str, actor: str) -> tuple[bool, str]:
    row = db.execute("SELECT status FROM requests WHERE id=?", (request_id,)).fetchone()
    if not row:
        return False, "Заявка не найдена."
    old = row["status"]
    if old not in TRANSITIONS.get(new_status, set()):
        return False, f"Переход запрещён: «{STATUS_LABELS.get(old, old)}» → «{STATUS_LABELS.get(new_status, new_status)}»."
    now = int(time.time())
    db.execute("UPDATE requests SET status=?,updated_at=? WHERE id=?", (new_status, now, request_id))
    add_audit(db, request_id, "status_changed", old, new_status, actor)
    return True, "Статус изменён."


def rate_limited(chat_id: int) -> bool:
    now = time.monotonic()
    hits = [value for value in RATE_LIMIT.get(chat_id, []) if now - value < 60]
    if len(hits) >= 20:
        RATE_LIMIT[chat_id] = hits
        return True
    hits.append(now)
    RATE_LIMIT[chat_id] = hits
    return False


def clean_text(value: str, limit: int = MAX_TEXT) -> str:
    value = " ".join(str(value).split())
    return value[:limit]


def public_faq_answer(text: str) -> str:
    """Отвечает на общие вопросы без сохранения текста и персональных данных."""
    q = clean_text(text, MAX_TEXT).casefold().replace("ё", "е")
    if any(word in q for word in ("цен", "стоим", "сколько", "900")):
        return (f"Стандартная проверка каталога до {CATALOG_MAX_ITEMS} товаров стоит {CATALOG_PRICE} ₽. "
                "Если товаров больше 500, стоимость оценивается отдельно.")
    if any(word in q for word in ("срок", "долго", "когда", "дня", "достав")):
        return (f"Срок стандартной проверки — до {CATALOG_DEADLINE_WORKDAYS} рабочих дней "
                "после согласования исходного файла и начала работ.")
    if any(word in q for word in ("что провер", "проверя", "услуг", "входит", "каталог")):
        return ("Проверяем Excel-каталог: ищем дубли артикулов, ошибки и пропуски цен, "
                "а также похожие товары. Похожие позиции отмечаются для проверки и автоматически не объединяются.")
    if any(word in q for word in ("отчет", "результат", "файл", "листы", "excel", "xlsx")):
        return ("Результат — отдельный Excel-отчёт. В проверенном формате есть листы «Каталог», "
                "«Дубликаты», «Ошибки» и «Похожие товары». Исходный файл не изменяется.")
    if any(word in q for word in ("объедин", "слиян", "похож")):
        return ("Похожие товары только отмечаются в отчёте для ручной проверки. "
                "Автоматического объединения позиций нет.")
    if any(word in q for word in ("оплат", "счет", "счёт", "чек", "перевод")):
        return ("Бот не принимает оплату и не выставляет счета автоматически. "
                "Порядок оплаты и документы согласуются с владельцем вручную до начала работ.")
    if any(word in q for word in ("заказ", "оформ", "заяв", "купить", "начать")):
        return (request_intake_enabled_message() if not intake_is_enabled()
                else "Чтобы оформить запрос, нажмите «Оставить заявку» и следуйте инструкциям бота.")
    if any(word in q for word in ("файл отправ", "прикреп", "загруз", "документ")):
        return ("Пожалуйста, пока не отправляйте файлы в Telegram. Передача и безопасное хранение "
                "клиентских каталогов ещё не включены.")
    if any(word in q for word in ("контакт", "связ", "оператор", "человек", "владел")):
        return "Вы можете задать здесь общий вопрос об услуге. Индивидуальные обращения пока не принимаются."
    return ("Я могу ответить на общие вопросы о цене, сроках, составе проверки, Excel-отчёте и оплате. "
            "Не отправляйте персональные данные, файлы или сведения о клиентах.")


def request_intake_enabled_message() -> str:
    return (
        "Приём заявок временно выключен до завершения проверки политики, "
        "места хранения базы, передачи данных и обязательных уведомлений. "
        "Пока можно посмотреть описание услуги. Не отправляйте персональные данные и файлы."
    )


def queue_ai_question_draft(db: sqlite3.Connection, owner_chat_id: int, request_id: int, question: str) -> bool:
    """Создаёт только внутренний черновик; внешняя передача закрыта тремя флагами."""
    if not (
        os.environ.get("AI_ENABLED") == "1"
        and os.environ.get("AI_DATA_TRANSFER_REVIEWED") == "1"
        and os.environ.get("AI_QUESTION_DRAFTS_ENABLED") == "1"
    ):
        return False
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from ai_operator import draft_customer_answer
        draft = draft_customer_answer(question)
        queue_message(
            db, owner_chat_id,
            f"AI-ЧЕРНОВИК ПО ВОПРОСУ №{request_id} (НЕ ОТПРАВЛЕН КЛИЕНТУ)\n"
            f"{draft.text}\n\nПроверка владельца обязательна. Ответить клиенту: "
            f"/reply {request_id} текст"
        )
        return True
    except Exception as exc:
        # Не журналируем вопрос, ответ модели, URL, ключ или текст исключения.
        queue_message(db, owner_chat_id,
            f"AI-черновик по вопросу №{request_id} не создан ({type(exc).__name__}). "
            "Ответь вручную через /reply.")
        return False


def owner_only(chat_id: int) -> bool:
    return bool(OWNER_CHAT_ID.isdigit() and str(chat_id) == OWNER_CHAT_ID)


def owner_command(text: str, chat_id: int, db: sqlite3.Connection) -> bool:
    if not text.startswith("/") or not owner_only(chat_id):
        return False
    command, _, argument = text.partition(" ")
    argument = argument.strip()
    if command in ("/help", "/admin"):
        queue_message(db, chat_id,
            "Команды владельца:\n/orders — последние заявки\n/order ID — карточка заявки\n"
            "/reply ID текст — ответ клиенту\n/invoice_issued ID — счёт вручную выставлен\n"
            "/paid ID — деньги проверены в банке\n/start_work ID — начать работу\n"
            "/delivered ID — результат передан\n/complete ID — закрыть заказ\n"
            "/cancel ID — отменить до начала исполнения\n/backup — локальная резервная копия.")
        return True
    if command == "/orders":
        rows = db.execute("SELECT id,kind,name,volume,status,created_at FROM requests ORDER BY id DESC LIMIT 10").fetchall()
        if not rows:
            queue_message(db, chat_id, "Заявок пока нет.")
        else:
            lines = ["Последние заявки:"]
            for row in rows:
                lines.append(f"№{row['id']} · {row['kind']} · {row['name'] or 'без имени'} · {row['volume'] or '—'} · {STATUS_LABELS.get(row['status'], row['status'])}")
            queue_message(db, chat_id, "\n".join(lines))
        return True
    if command == "/backup":
        BACKUP_REQUESTS.add(chat_id)
        queue_message(db, chat_id, "Запрос резервной копии принят. Файл будет создан локально после фиксации команды.")
        return True
    if command == "/order":
        if not argument.isdigit():
            queue_message(db, chat_id, "Формат: /order ID")
            return True
        row = db.execute("SELECT * FROM requests WHERE id=?", (int(argument),)).fetchone()
        if not row:
            queue_message(db, chat_id, "Заявка не найдена.")
        else:
            queue_message(db, chat_id,
                f"Заявка №{row['id']}\nТип: {row['kind']}\nИмя: {row['name'] or '—'}\n"
                f"Компания: {row['company'] or '—'}\nОбъём: {row['volume'] or '—'}\n"
                f"Задача: {row['problem'] or '—'}\nЧастота: {row['frequency'] or '—'}\n"
                f"Статус: {STATUS_LABELS.get(row['status'], row['status'])}\n"
                f"Telegram ID клиента: {row['chat_id']}")
        return True
    if command == "/reply":
        match = re.match(r"^(\d+)\s+(.+)$", argument, re.S)
        if not match:
            queue_message(db, chat_id, "Формат: /reply ID текст")
            return True
        request_id, message = int(match.group(1)), clean_text(match.group(2), 3500)
        row = db.execute("SELECT chat_id,status FROM requests WHERE id=?", (request_id,)).fetchone()
        if not row:
            queue_message(db, chat_id, "Заявка не найдена.")
        else:
            queue_message(db, row["chat_id"], "Сообщение от КаталогПрофи:\n" + message)
            if row["status"] == "question_new":
                db.execute("UPDATE requests SET status='answered',updated_at=? WHERE id=?", (int(time.time()), request_id))
                add_audit(db, request_id, "question_answered", "question_new", "answered", "owner")
            queue_message(db, chat_id, f"Ответ по заявке №{request_id} поставлен в очередь отправки.")
        return True
    if command in ("/invoice_issued", "/paid", "/start_work", "/delivered", "/complete", "/cancel"):
        if not argument.isdigit():
            queue_message(db, chat_id, f"Формат: {command} ID")
            return True
        target = {
            "/invoice_issued": "invoice_issued", "/paid": "paid",
            "/start_work": "in_progress", "/delivered": "delivered",
            "/complete": "completed", "/cancel": "cancelled",
        }[command]
        ok, message = change_status(db, int(argument), target, "owner")
        if ok:
            row = db.execute("SELECT chat_id FROM requests WHERE id=?", (int(argument),)).fetchone()
            customer_text = {
                "invoice_issued": "Владелец сообщил, что счёт выставлен через «Мой налог». Он отправит его отдельно.",
                "paid": "Владелец подтвердил поступление оплаты. Спасибо! Заказ ожидает начала работы.",
                "in_progress": "Заказ принят в работу. Срок согласуется после подтверждения исходного файла и состава работ.",
                "delivered": "Результат работы передан. Если есть вопросы, ответьте на это сообщение.",
                "completed": "Заказ закрыт. Спасибо за обращение!",
                "cancelled": "Заявка отменена владельцем. Если у вас остались вопросы, напишите владельцу.",
            }[target]
            queue_message(db, row["chat_id"], customer_text)
            if target == "paid":
                message += " Перед началом работы проверь исходный файл и согласованный объём; чек сформируй в «Мой налог»."
        queue_message(db, chat_id, message)
        return True
    return False


def handle_update(update: dict, db: sqlite3.Connection | None = None) -> bool:
    owns_db = db is None
    db = db or connect_db()
    update_id = update.get("update_id")
    if not isinstance(update_id, int):
        if owns_db:
            db.close()
        return False
    try:
        db.execute("BEGIN IMMEDIATE")
        try:
            db.execute("INSERT INTO updates(update_id,created_at) VALUES(?,?)", (update_id, int(time.time())))
        except sqlite3.IntegrityError:
            db.rollback()
            return False
        message = update.get("message") or {}
        chat = message.get("chat") or {}
        if chat.get("type") != "private" or not isinstance(chat.get("id"), int):
            db.commit()
            return True
        chat_id = chat["id"]
        text = clean_text(message.get("text") or "")
        if rate_limited(chat_id):
            queue_message(db, chat_id, "Слишком много сообщений. Подождите минуту и попробуйте снова.")
            db.commit()
            return True
        if not text:
            queue_message(db, chat_id, "Принимаю только текстовые сообщения. Не отправляйте файлы и документы.", MENU)
            db.commit()
            return True
        now = int(time.time())
        row = db.execute(
            "SELECT state,name,company,volume,problem,frequency FROM clients WHERE chat_id=?",
            (chat_id,),
        ).fetchone()
        state = row["state"] if row else "idle"

        if owner_command(text, chat_id, db):
            db.commit()
            return True

        if text in ("/myid",):
            queue_message(db, chat_id, f"Числовой Telegram ID: {chat_id}. Это не пароль и не токен.", MENU)
        elif text in ("/start", "Меню"):
            queue_message(db, chat_id,
                "Здравствуйте! Я официальный помощник сервиса «КаталогПрофи».\n"
                "Помогаю узнать условия, оставить запрос и следить за статусом.\n"
                "Стандартный пакет: до 500 товаров — 900 ₽; срок до 2 рабочих дней "
                "после согласования файла, объёма и старта. Бот не принимает оплату.", MENU)
        elif text in ("/help",):
            queue_message(db, chat_id, "Выберите пункт меню. Команды: /start, /status, /privacy, /delete, /stop.", MENU)
        elif text in ("/privacy",):
            queue_message(db, chat_id, "Политика обработки данных: " + (PRIVACY_URL or "пока не опубликована") + "\nНе отправляйте файлы и чувствительные сведения.", MENU)
        elif text in ("/status", "Мои заявки"):
            rows = db.execute("SELECT id,kind,status,created_at FROM requests WHERE chat_id=? ORDER BY id DESC LIMIT 5", (chat_id,)).fetchall()
            if not rows:
                queue_message(db, chat_id, "У вас пока нет сохранённых заявок.", MENU)
            else:
                lines = ["Ваши последние обращения:"]
                for item in rows:
                    lines.append(f"№{item['id']} · {item['kind']} · {STATUS_LABELS.get(item['status'], item['status'])}")
                queue_message(db, chat_id, "\n".join(lines), MENU)
        elif text in ("/delete", "Удалить мои данные"):
            db.execute("DELETE FROM outbox WHERE chat_id=?", (chat_id,))
            db.execute("DELETE FROM audit WHERE request_id IN (SELECT id FROM requests WHERE chat_id=?)", (chat_id,))
            db.execute("DELETE FROM requests WHERE chat_id=?", (chat_id,))
            db.execute("DELETE FROM clients WHERE chat_id=?", (chat_id,))
            PENDING_CONSENTS.pop(chat_id, None)
            RATE_LIMIT.pop(chat_id, None)
            queue_message(db, chat_id,
                "Данные заявок и анкеты удалены из локальной базы бота. "
                "Это не удаляет данные, которые хранит сам Telegram. Сообщения, уже доставленные владельцу, "
                "могут остаться в его истории Telegram и должны быть удалены владельцем вручную. "
                "Также могут сохраняться документы, которые владелец обязан хранить по закону.", MENU)
        elif text in ("/stop",):
            PENDING_CONSENTS.pop(chat_id, None)
            if row:
                db.execute("UPDATE clients SET state='idle',updated_at=? WHERE chat_id=?", (now, chat_id))
            queue_message(db, chat_id, "Текущий диалог остановлен. Для нового обращения используйте меню.", MENU)
        elif text in ("Услуга и тариф",):
            queue_message(db, chat_id,
                "КаталогПрофи проверяет Excel-каталоги: ищет дубли артикулов, ошибки и пропуски цен, "
                "похожие товары. Похожие позиции не объединяются автоматически.\n"
                "Стандарт: до 500 товаров — 900 ₽, срок 2 рабочих дня после согласования исходника и старта. "
                "Свыше 500 товаров — индивидуальная оценка. Бот не принимает оплату.", MENU)
        elif text == "Задать вопрос":
            PUBLIC_QUESTION_MODE.add(chat_id)
            queue_message(
                db, chat_id,
                "Задайте общий вопрос об услуге одним сообщением. Я отвечу по цене, срокам, "
                "составу проверки, отчёту и оплате. Текст вопроса не сохраняется. "
                "Не отправляйте персональные данные и файлы.",
                MENU,
            )
        elif text == "Оставить заявку":
            if not intake_is_enabled():
                queue_message(db, chat_id, request_intake_enabled_message(), MENU)
            else:
                PENDING_CONSENTS[chat_id] = "catalog"
                queue_message(db, chat_id, consent_text(), [["Согласен", "Не согласен"], ["/stop"]])
        elif text == "Не согласен" and chat_id in PENDING_CONSENTS:
            PENDING_CONSENTS.pop(chat_id, None)
            queue_message(db, chat_id, "Без согласия ничего не сохраняю.", MENU)
        elif text == "Согласен" and chat_id in PENDING_CONSENTS:
            purpose = PENDING_CONSENTS.pop(chat_id)
            db.execute("""
                INSERT INTO clients(chat_id,state,consent_at,consent_version,consent_text,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?)
                ON CONFLICT(chat_id) DO UPDATE SET state=excluded.state,consent_at=excluded.consent_at,
                consent_version=excluded.consent_version,consent_text=excluded.consent_text,updated_at=excluded.updated_at
            """, (chat_id, "question" if purpose == "question" else "name", now, POLICY_VERSION, consent_text(), now, now))
            if purpose == "question":
                queue_message(db, chat_id, "Напишите вопрос одним сообщением (до 1500 символов). Не прикладывайте файлы, пароли и данные третьих лиц.")
            else:
                queue_message(db, chat_id, "Как к вам обращаться? Укажите имя или рабочее название компании (2–100 символов).", [["/stop"]])
        elif state == "question" and row:
            question = clean_text(text)
            if len(question) < 5:
                queue_message(db, chat_id, "Опишите вопрос чуть подробнее (минимум 5 символов).")
            else:
                db.execute("UPDATE clients SET state='idle',updated_at=? WHERE chat_id=?", (now, chat_id))
                cursor = db.execute(
                    "INSERT INTO requests(chat_id,kind,problem,status,consent_version,consent_at,created_at,updated_at) "
                    "SELECT ?, 'question', ?, 'question_new', consent_version, consent_at, ?, ? FROM clients WHERE chat_id=?",
                    (chat_id, question, now, now, chat_id),
                )
                request_id = cursor.lastrowid
                add_audit(db, request_id, "question_created", None, "question_new", "customer")
                if OWNER_CHAT_ID.isdigit():
                    queue_message(db, int(OWNER_CHAT_ID), f"Новый вопрос №{request_id}. Открой /order {request_id}; ответь /reply {request_id} текст.")
                    queue_ai_question_draft(db, int(OWNER_CHAT_ID), request_id, question)
                queue_message(db, chat_id, f"Вопрос №{request_id} принят. Владелец ответит вручную, когда сможет.", MENU)
        elif state == "name" and row:
            if len(text) < 2:
                queue_message(db, chat_id, "Имя слишком короткое. Укажите минимум 2 символа.")
            else:
                db.execute("UPDATE clients SET name=?,state='company',updated_at=? WHERE chat_id=?", (text[:100], now, chat_id))
                queue_message(db, chat_id, "Название компании (или «Пропустить»).")
        elif state == "company" and row:
            company = "" if text.lower() == "пропустить" else text[:120]
            db.execute("UPDATE clients SET company=?,state='volume',updated_at=? WHERE chat_id=?", (company, now, chat_id))
            queue_message(db, chat_id, "Какой размер каталога?", VOLUME_OPTIONS)
        elif state == "volume" and row:
            if text not in sum(VOLUME_OPTIONS, []):
                queue_message(db, chat_id, "Выберите один из вариантов кнопками.", VOLUME_OPTIONS)
            else:
                db.execute("UPDATE clients SET volume=?,state='problem',updated_at=? WHERE chat_id=?", (text, now, chat_id))
                queue_message(db, chat_id, "Что нужно проверить?", PROBLEM_OPTIONS)
        elif state == "problem" and row:
            if text not in sum(PROBLEM_OPTIONS, []):
                queue_message(db, chat_id, "Выберите вариант кнопками.", PROBLEM_OPTIONS)
            else:
                db.execute("UPDATE clients SET problem=?,state='frequency',updated_at=? WHERE chat_id=?", (text, now, chat_id))
                queue_message(db, chat_id, "Как часто обновляется каталог?", FREQUENCY_OPTIONS)
        elif state == "frequency" and row:
            if text not in sum(FREQUENCY_OPTIONS, []):
                queue_message(db, chat_id, "Выберите вариант кнопками.", FREQUENCY_OPTIONS)
            else:
                db.execute("UPDATE clients SET frequency=?,state='idle',updated_at=? WHERE chat_id=?", (text, now, chat_id))
                data = db.execute("SELECT name,company,volume,problem FROM clients WHERE chat_id=?", (chat_id,)).fetchone()
                standard = data["volume"] in ("До 300", "301–500")
                status = "standard_quote" if standard else "manual_review"
                cursor = db.execute("""
                    INSERT INTO requests(chat_id,kind,name,company,volume,problem,frequency,status,consent_version,consent_at,created_at,updated_at)
                    SELECT ?, 'catalog', ?, ?, ?, ?, ?, ?, consent_version, consent_at, ?, ?
                    FROM clients WHERE chat_id=?
                """, (chat_id, data["name"], data["company"], data["volume"], data["problem"], text, status, now, now, chat_id))
                request_id = cursor.lastrowid
                add_audit(db, request_id, "request_created", None, status, "customer")
                if OWNER_CHAT_ID.isdigit():
                    queue_message(db, int(OWNER_CHAT_ID),
                        f"Новая заявка №{request_id}. Открой /order {request_id}; для ответа /reply {request_id} текст.")
                if standard:
                    reply = (f"Заявка №{request_id} принята предварительно. Пакет до 500 товаров — {CATALOG_PRICE} ₽, "
                             f"срок — до {CATALOG_DEADLINE_WORKDAYS} рабочих дней после согласования исходного файла и старта. "
                             "Это не подтверждение заказа и не платёжная ссылка. Владелец проверит задачу.")
                else:
                    reply = f"Заявка №{request_id} передана владельцу для индивидуальной оценки. Цена и срок будут согласованы отдельно."
                queue_message(db, chat_id, reply, MENU)
        elif text == "Запросить счёт":
            request = db.execute(
                "SELECT id,status,volume FROM requests WHERE chat_id=? AND kind='catalog' ORDER BY id DESC LIMIT 1",
                (chat_id,),
            ).fetchone()
            if not request or request["status"] != "standard_quote":
                queue_message(db, chat_id, "Запросить счёт можно после предварительного предложения по стандартному пакету.", MENU)
            elif not OWNER_CHAT_ID.isdigit():
                queue_message(db, chat_id, "Владелец ещё не настроил уведомления. Счёт не запрошен.", MENU)
            else:
                db.execute("UPDATE requests SET status='invoice_requested',updated_at=? WHERE id=?", (now, request["id"]))
                add_audit(db, request["id"], "invoice_requested", "standard_quote", "invoice_requested", "customer")
                queue_message(db, int(OWNER_CHAT_ID),
                    f"Клиент запросил счёт по заявке №{request['id']}. Проверь объём и условия, вручную выставь счёт в «Мой налог» и отправь его клиенту. Затем /invoice_issued {request['id']}. После проверки денег в банке — /paid {request['id']}.")
                queue_message(db, chat_id, "Запрос передан владельцу. Он проверит условия и вручную оформит счёт через «Мой налог». Бот не принимает оплату.", MENU)
        else:
            # Свободный текст в обычном состоянии трактуем как общий FAQ-вопрос.
            # Не записываем текст в БД и не отправляем его внешним AI-сервисам.
            PUBLIC_QUESTION_MODE.discard(chat_id)
            queue_message(db, chat_id, public_faq_answer(text), MENU)

        db.commit()
        if chat_id in BACKUP_REQUESTS:
            BACKUP_REQUESTS.discard(chat_id)
            backup_path = create_backup()
            db.execute("BEGIN IMMEDIATE")
            queue_message(db, chat_id, f"Резервная копия создана локально: {backup_path}. Храните её в защищённом месте.")
            db.commit()
        return True
    except Exception:
        db.rollback()
        raise
    finally:
        if owns_db:
            db.close()


def create_backup() -> str:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    target = DB_PATH.parent / f"backup-{stamp}.sqlite3"
    source = connect_db(DB_PATH)
    destination = sqlite3.connect(target)
    try:
        source.backup(destination)
        destination.commit()
    finally:
        destination.close()
        source.close()
    try:
        target.chmod(0o600)
    except OSError:
        pass
    backups = sorted(DB_PATH.parent.glob("backup-*.sqlite3"), key=lambda item: item.stat().st_mtime, reverse=True)
    for old in backups[7:]:
        old.unlink(missing_ok=True)
    return str(target)


def purge_expired(db: sqlite3.Connection):
    if RETENTION_DAYS <= 0:
        return
    cutoff = int(time.time()) - RETENTION_DAYS * 86400
    old_ids = [row["id"] for row in db.execute(
        "SELECT id FROM requests WHERE updated_at<? AND status IN ('completed','cancelled','answered','question_new','standard_quote','manual_review','delivered','invoice_requested','invoice_issued')",
        (cutoff,),
    )]
    if old_ids:
        placeholders = ",".join("?" for _ in old_ids)
        db.execute(f"DELETE FROM audit WHERE request_id IN ({placeholders})", old_ids)
        db.execute(f"DELETE FROM requests WHERE id IN ({placeholders})", old_ids)
    db.execute("DELETE FROM clients WHERE updated_at<? AND chat_id NOT IN (SELECT chat_id FROM requests)", (cutoff,))
    db.execute("DELETE FROM updates WHERE created_at<?", (int(time.time()) - 30 * 86400,))
    db.execute("DELETE FROM audit WHERE created_at<?", (int(time.time()) - 180 * 86400,))
    db.commit()


def run_polling():
    db = connect_db()
    offset = None
    print("[оператор] polling запущен; Ctrl+C — остановка")
    try:
        while not STOP_EVENT.is_set():
            try:
                purge_expired(db)
                flush_outbox(db)
                payload = {"timeout": 25, "allowed_updates": ["message"]}
                if offset is not None:
                    payload["offset"] = offset
                updates = telegram_call("getUpdates", payload) or []
                for update in updates:
                    handle_update(update, db)
                    update_id = update.get("update_id")
                    if isinstance(update_id, int):
                        offset = max(offset or 0, update_id + 1)
                flush_outbox(db)
            except KeyboardInterrupt:
                break
            except Exception as exc:
                print(f"[оператор] временная ошибка {type(exc).__name__}; повтор через 5 секунд")
                STOP_EVENT.wait(5)
    finally:
        db.close()
        print("[оператор] остановлен")


def make_handler():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/health":
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(json.dumps({"status": "ok", "version": VERSION}).encode("utf-8"))

        def do_POST(self):
            expected_path = "/telegram/webhook/" + WEBHOOK_SECRET if WEBHOOK_SECRET else ""
            if not WEBHOOK_SECRET or self.path != expected_path:
                self.send_error(404)
                return
            if self.headers.get("X-Telegram-Bot-Api-Secret-Token") != WEBHOOK_SECRET:
                self.send_error(403)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0 or length > MAX_BODY:
                    self.send_error(413)
                    return
                update = json.loads(self.rfile.read(length).decode("utf-8"))
                if not isinstance(update, dict):
                    self.send_error(400)
                    return
                db = connect_db()
                try:
                    handle_update(update, db)
                    flush_outbox(db)
                finally:
                    db.close()
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"ok")
            except Exception:
                # Не раскрываем детали БД, токенов или входящего сообщения в HTTP-ответе.
                self.send_error(500)

        def log_message(self, fmt, *args):
            print("[оператор] HTTP-запрос")

    return Handler


def outbox_worker():
    while not STOP_EVENT.is_set():
        try:
            db = connect_db()
            try:
                purge_expired(db)
                flush_outbox(db)
            finally:
                db.close()
        except Exception as exc:
            print(f"[оператор] фоновая очередь: {type(exc).__name__}")
        STOP_EVENT.wait(5)


def run_webhook():
    if not WEBHOOK_SECRET:
        raise SystemExit("Для webhook задайте TELEGRAM_WEBHOOK_SECRET")
    worker = threading.Thread(target=outbox_worker, name="outbox-worker", daemon=True)
    worker.start()
    server = ThreadingHTTPServer(("0.0.0.0", PORT), make_handler())
    server.daemon_threads = True
    print(f"[оператор] webhook слушает порт {PORT}; health: /health")
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def main():
    try:
        os.umask(0o077)
    except OSError:
        pass
    if "--backup" in sys.argv:
        print(create_backup())
        return
    if not BOT_TOKEN:
        raise SystemExit("Не задан TELEGRAM_BOT_TOKEN")
    if BOT_MODE not in ("polling", "webhook"):
        raise SystemExit("BOT_MODE должен быть polling или webhook")
    if BOT_MODE == "webhook":
        run_webhook()
    else:
        run_polling()


if __name__ == "__main__":
    main()
