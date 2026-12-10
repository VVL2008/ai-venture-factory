#!/usr/bin/env python3
"""Минимальный Telegram-оператор КаталогПрофи: только личные чаты с ботом."""
from __future__ import annotations
import json, os, re, sqlite3, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request, urlopen

BOT_TOKEN=os.environ.get("TELEGRAM_BOT_TOKEN","")
WEBHOOK_SECRET=os.environ.get("TELEGRAM_WEBHOOK_SECRET","")
DB_PATH=Path(os.environ.get("OPERATOR_DB_PATH","operator-data/operator.sqlite3"))
MAX_BODY=64*1024
PORT=int(os.environ.get("PORT","8080"))
BOT_MODE=os.environ.get("BOT_MODE","webhook").strip().lower()
OWNER_CHAT_ID=os.environ.get("OWNER_CHAT_ID","").strip()
# Утверждённый владельцем пакет. Не является разрешением принимать оплату.
CATALOG_PRICE_500=900
CATALOG_MAX_ITEMS=500
CATALOG_DEADLINE_WORKDAYS=2
PRIVACY_URL=os.environ.get("PRIVACY_URL","").strip()
PD_COMPLIANCE_APPROVED=os.environ.get("PD_COMPLIANCE_APPROVED","0").strip()=="1"
POLICY_VERSION=os.environ.get("PD_POLICY_VERSION","").strip()
CONSENT_TEXT=CONSENT+"\nСогласие запрашивается отдельным сообщением. Если не согласны, выберите «Не согласен»."
PENDING_CONSENTS=set()
MENU=[["Узнать об услуге","Оставить заявку"],["Запросить счёт","Задать вопрос"],["Удалить мои данные"]]
CONSENT=("Для ответа на заявку бот сохранит ваш Telegram ID и ответы о задаче. "
"Не отправляйте пароли, данные третьих лиц и конфиденциальные каталоги. Политика: "+PRIVACY_URL+
"\nСогласны на обработку этих данных для ответа на ваш запрос?")

def connect_db(path=DB_PATH):
    path.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(path)
    db.execute("CREATE TABLE IF NOT EXISTS updates(update_id INTEGER PRIMARY KEY,created_at INTEGER NOT NULL)")
    db.execute("""CREATE TABLE IF NOT EXISTS clients(
      chat_id INTEGER PRIMARY KEY,state TEXT NOT NULL DEFAULT 'idle',consent_at INTEGER,
      name TEXT,volume TEXT,problem TEXT,frequency TEXT,consent_version TEXT,consent_text TEXT,
      created_at INTEGER NOT NULL,updated_at INTEGER NOT NULL)""")
    columns={row[1] for row in db.execute("PRAGMA table_info(clients)").fetchall()}
    if "consent_version" not in columns: db.execute("ALTER TABLE clients ADD COLUMN consent_version TEXT")
    if "consent_text" not in columns: db.execute("ALTER TABLE clients ADD COLUMN consent_text TEXT")
    db.execute("""CREATE TABLE IF NOT EXISTS requests(
      id INTEGER PRIMARY KEY AUTOINCREMENT,chat_id INTEGER NOT NULL,name TEXT,volume TEXT,
      problem TEXT,frequency TEXT,status TEXT NOT NULL DEFAULT 'new',created_at INTEGER NOT NULL)""")
    db.commit()
    return db

def telegram_call(method,payload):
    if not BOT_TOKEN: raise RuntimeError("Не задан TELEGRAM_BOT_TOKEN")
    req=Request("https://api.telegram.org/bot"+BOT_TOKEN+"/"+method,
      data=json.dumps(payload,ensure_ascii=False).encode(),
      headers={"Content-Type":"application/json"},method="POST")
    with urlopen(req,timeout=45) as response: result=json.loads(response.read().decode())
    if not result.get("ok"): raise RuntimeError("Ошибка Telegram API")
    return result.get("result")

def send_message(chat_id,text,keyboard=None):
    payload={"chat_id":chat_id,"text":text}
    if keyboard: payload["reply_markup"]={"keyboard":keyboard,"resize_keyboard":True}
    telegram_call("sendMessage",payload)

def catalog_count(value):
    numbers=re.findall(r"\d+",value.replace(" ",""))
    if not numbers: return None
    try: return int("".join(numbers))
    except ValueError: return None

def handle_update(update,db=None):
    db=db or connect_db()
    update_id=update.get("update_id")
    if not isinstance(update_id,int): return
    try:
        db.execute("INSERT INTO updates VALUES (?,?)",(update_id,int(time.time())))
        db.commit()
    except sqlite3.IntegrityError: return
    message=update.get("message") or {}
    chat=message.get("chat") or {}
    if chat.get("type")!="private": return
    chat_id=chat.get("id")
    if not isinstance(chat_id,int): return
    text=" ".join(str(message.get("text") or "").split())[:1000]
    if not text:
        send_message(chat_id,"Пока принимаю только текст. Файлы не отправляйте.",MENU); return
    now=int(time.time())
    row=db.execute("SELECT state,consent_at,name,volume,problem,frequency FROM clients WHERE chat_id=?",(chat_id,)).fetchone()
    state,consent_at,name,volume,problem,frequency=row if row else ("idle",None,None,None,None,None)
    if text=="/myid":
        send_message(chat_id,f"Ваш числовой Telegram ID: {chat_id}. Это не секрет. Для настройки уведомлений владельца добавьте его в OWNER_CHAT_ID на устройстве или хостинге.",MENU); return
    if text=="/start":
        send_message(chat_id,"Здравствуйте! Я помощник КаталогПрофи. Помогаю принять заявку на проверку Excel-каталога. Типовой пакет: до 500 товаров, 900 ₽, срок 2 рабочих дня после согласования файла и условий. Бот не принимает оплату. Нестандартные условия, возвраты и споры — владельцу.",MENU); return
    if text=="/privacy":
        send_message(chat_id,"Политика и контакты: "+PRIVACY_URL,MENU); return
    if text.startswith(("/invoice_issued ","/paid ","/reply ")):
        if not OWNER_CHAT_ID or str(chat_id)!=OWNER_CHAT_ID:
            send_message(chat_id,"Команда доступна только владельцу.",MENU); return
        command,_,argument=text.partition(" ")
        parts=argument.split(" ",1)
        if not parts or not parts[0].isdigit():
            send_message(chat_id,"Формат: /invoice_issued ID, /paid ID или /reply ID текст",MENU); return
        request_id=int(parts[0])
        request=db.execute("SELECT chat_id,status FROM requests WHERE id=?",(request_id,)).fetchone()
        if not request:
            send_message(chat_id,"Заявка не найдена.",MENU); return
        customer_id,status=request
        if command=="/invoice_issued":
            if status!="invoice_requested":
                send_message(chat_id,"Счёт можно отметить только после запроса клиента и только один раз.",MENU); return
            db.execute("UPDATE requests SET status='invoice_issued' WHERE id=?",(request_id,)); db.commit()
            send_message(customer_id,"Владелец сообщил, что счёт выставлен через «Мой налог». Проверьте сообщение или реквизиты, которые он отправил отдельно. Оплата — переводом напрямую владельцу. Не отправляйте данные карты боту.",MENU)
            send_message(chat_id,f"Заявка №{request_id}: счёт отмечен как выставленный. Отправьте сам счёт клиенту отдельно через «Мой налог».",MENU); return
        if command=="/paid":
            if status!="invoice_issued":
                send_message(chat_id,"Отметить оплату можно только после выставления счёта. Сначала проверьте поступление денег в своём банке.",MENU); return
            db.execute("UPDATE requests SET status='paid' WHERE id=?",(request_id,)); db.commit()
            send_message(customer_id,"Владелец подтвердил поступление оплаты. Спасибо! Срок выполнения начинается после согласования исходного файла и состава работ.",MENU)
            send_message(chat_id,f"Заявка №{request_id}: оплата отмечена вручную.",MENU); return
        if command=="/reply":
            if len(parts)<2 or not parts[1].strip():
                send_message(chat_id,"Формат: /reply ID текст сообщения",MENU); return
            send_message(customer_id,parts[1].strip(),MENU)
            send_message(chat_id,f"Сообщение по заявке №{request_id} отправлено.",MENU); return
    if text in ("Удалить мои данные","/delete"):
        db.execute("DELETE FROM requests WHERE chat_id=?",(chat_id,))
        db.execute("DELETE FROM clients WHERE chat_id=?",(chat_id,)); db.commit()
        PENDING_CONSENTS.discard(chat_id)
        send_message(chat_id,"Данные заявок и состояние диалога удалены из локальной базы бота. Технические журналы Telegram и данные, которые обрабатывает сам Telegram, этой командой не удаляются.",MENU); return
    if text=="/stop":
        db.execute("UPDATE clients SET state='idle',updated_at=? WHERE chat_id=?",(now,chat_id)); db.commit()
        send_message(chat_id,"Диалог остановлен. Для нового обращения отправьте /start.",MENU); return
    if text=="Узнать об услуге":
        send_message(chat_id,"Проверяем XLSX-каталоги: дубли артикулов, пропуски и ошибки цен, похожие товары. Похожие позиции не объединяются автоматически. Стандартный пакет: до 500 товаров — 900 ₽, срок 2 рабочих дня после согласования файла и условий. Оплата пока оформляется только владельцем вручную после проверки платёжного провайдера.",MENU); return
    if text=="Оставить заявку":
        if not PRIVACY_URL.startswith("https://") or not PD_COMPLIANCE_APPROVED or not POLICY_VERSION:
            send_message(chat_id,"Приём заявок пока отключён. Владелец завершает проверку политики, места хранения данных и обязательных уведомлений. Не отправляйте сюда персональные данные или файлы.",MENU); return
        PENDING_CONSENTS.add(chat_id)
        send_message(chat_id,CONSENT_TEXT,[["Согласен","Не согласен"],["/stop"]]); return
    if text=="Не согласен" and chat_id in PENDING_CONSENTS:
        PENDING_CONSENTS.discard(chat_id)
        send_message(chat_id,"Без согласия заявку не сохраняю. Никакие сведения о заявке не записаны.",MENU); return
    if text=="Согласен" and chat_id in PENDING_CONSENTS:
        PENDING_CONSENTS.discard(chat_id)
        db.execute("""INSERT INTO clients(chat_id,state,consent_at,consent_version,consent_text,created_at,updated_at)
          VALUES(?,'name',?,?,?,?,?) ON CONFLICT(chat_id) DO UPDATE SET
          state='name',consent_at=excluded.consent_at,consent_version=excluded.consent_version,
          consent_text=excluded.consent_text,updated_at=excluded.updated_at""",
          (chat_id,now,POLICY_VERSION,CONSENT_TEXT,now,now))
        db.commit()
        send_message(chat_id,"Согласие получено. Как к вам обращаться? Можно указать имя или название компании."); return
    if state=="name":
        db.execute("UPDATE clients SET name=?,state='volume',updated_at=? WHERE chat_id=?",(text,now,chat_id)); db.commit()
        send_message(chat_id,"Сколько примерно товаров в каталоге? Укажите число."); return
    if state=="volume":
        db.execute("UPDATE clients SET volume=?,state='problem',updated_at=? WHERE chat_id=?",(text,now,chat_id)); db.commit()
        send_message(chat_id,"Что проверить: дубли, цены, похожие товары или всё вместе?"); return
    if state=="problem":
        db.execute("UPDATE clients SET problem=?,state='frequency',updated_at=? WHERE chat_id=?",(text,now,chat_id)); db.commit()
        send_message(chat_id,"Как часто обновляется каталог: разово, еженедельно или ежемесячно?"); return
    if state=="frequency":
        db.execute("UPDATE clients SET frequency=?,state='idle',updated_at=? WHERE chat_id=?",(text,now,chat_id))
        count=catalog_count(volume or "")
        standard=count is not None and 0<count<=CATALOG_MAX_ITEMS
        status="standard_quote" if standard else "manual_review"
        db.execute("""INSERT INTO requests(chat_id,name,volume,problem,frequency,status,created_at)
          SELECT chat_id,name,volume,problem,frequency,?,? FROM clients WHERE chat_id=?""",(status,now,chat_id))
        db.commit()
        request_id=db.execute("SELECT last_insert_rowid()").fetchone()[0]
        if standard:
            answer=(f"Заявка №{request_id} записана. По указанному объёму подходит стандартный пакет: до {CATALOG_MAX_ITEMS} товаров — {CATALOG_PRICE_500} ₽, срок {CATALOG_DEADLINE_WORKDAYS} рабочих дня. "
            "Это предварительное предложение, не подтверждение заказа и не платёжная ссылка. Владелец проверит задачу и согласует безопасную передачу файла. Оплата ботом отключена.")
        else:
            answer=f"Заявка №{request_id} записана для ручной оценки. Цена и срок будут согласованы владельцем. Бот не принимает оплату."
        if OWNER_CHAT_ID:
            notice=(f"Новая заявка КаталогПрофи №{request_id}. Telegram ID: {chat_id}. Имя/компания: {name}. "
                    f"Объём: {volume}. Задача: {problem}. Частота: {text}. "
                    "Ответьте клиенту вручную через /reply ID текст. Не просите отправлять конфиденциальные файлы в Telegram.")
            try: send_message(int(OWNER_CHAT_ID),notice)
            except Exception: print("[оператор] не удалось уведомить владельца о новой заявке")
        send_message(chat_id,answer,MENU); return
    if text=="Запросить счёт":
        request=db.execute("SELECT id,volume,problem,status FROM requests WHERE chat_id=? ORDER BY id DESC LIMIT 1",(chat_id,)).fetchone()
        if not request or request[3] not in ("standard_quote","invoice_requested"):
            send_message(chat_id,"Сначала оставьте заявку. Запросить счёт можно после предварительного предложения по стандартному пакету.",MENU); return
        if not OWNER_CHAT_ID:
            send_message(chat_id,"Запрос счёта пока не подключён: владелец настраивает уведомления. Ничего оплачивать не нужно.",MENU); return
        request_id,req_volume,req_problem,req_status=request
        if req_status=="invoice_requested":
            send_message(chat_id,"Запрос счёта уже передан владельцу. Дождитесь ответа; повторно отправлять не нужно.",MENU); return
        notice=(f"Новый запрос счёта КаталогПрофи №{request_id}. Клиент Telegram ID: {chat_id}. "
                f"Объём: {req_volume}. Задача: {req_problem}. Тариф: до 500 товаров — 900 ₽. "
                f"Проверьте заявку, затем вручную выставьте счёт в «Мой налог» и отправьте его клиенту. "
                f"После отправки отметьте: /invoice_issued {request_id}. После проверки поступления денег в банке отметьте: /paid {request_id}.")
        try:
            send_message(int(OWNER_CHAT_ID),notice)
        except Exception:
            send_message(chat_id,"Не удалось уведомить владельца. Попробуйте позже; счёт не запрошен.",MENU); return
        db.execute("UPDATE requests SET status='invoice_requested' WHERE id=?",(request_id,)); db.commit()
        send_message(chat_id,"Запрос счёта передан владельцу. Он проверит заявку, вручную выставит счёт в «Мой налог» и отправит его вам. Бот не принимает оплату и не видит ваш банковский счёт.",MENU); return
    if text=="Задать вопрос":
        db.execute("UPDATE clients SET state='question',updated_at=? WHERE chat_id=?",(now,chat_id)); db.commit()
        send_message(chat_id,"Напишите вопрос одним сообщением. Не прикладывайте файлы и секретные данные."); return
    if state=="question":
        db.execute("UPDATE clients SET state='idle',updated_at=? WHERE chat_id=?",(now,chat_id)); db.commit()
        send_message(chat_id,"Спасибо. Вопрос сохранён для ответа оператора. Нестандартные вопросы пока не отвечаются автоматически.",MENU); return
    send_message(chat_id,"Выберите действие в меню или отправьте /start.",MENU)

def make_handler():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path=="/health":
                self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
            else: self.send_error(404)
        def do_POST(self):
            if not WEBHOOK_SECRET or self.path!="/telegram/webhook/"+WEBHOOK_SECRET:
                self.send_error(404); return
            if self.headers.get("X-Telegram-Bot-Api-Secret-Token")!=WEBHOOK_SECRET:
                self.send_error(403); return
            try:
                length=int(self.headers.get("Content-Length","0"))
                if length<=0 or length>MAX_BODY: self.send_error(413); return
                update=json.loads(self.rfile.read(length).decode("utf-8"))
                handle_update(update)
                self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
            except Exception:
                self.send_error(400)
        def log_message(self,fmt,*args): print("[оператор] запрос обработан")
    return Handler

def run_polling():
    """Бесплатный режим для Termux: бот сам забирает обновления без публичного HTTPS-сервера."""
    offset=None
    print("[оператор] режим long polling запущен; остановка: Ctrl+C")
    while True:
        payload={"timeout":25,"allowed_updates":["message"]}
        if offset is not None: payload["offset"]=offset
        try:
            updates=telegram_call("getUpdates",payload) or []
            for update in updates:
                handle_update(update)
                update_id=update.get("update_id")
                if isinstance(update_id,int): offset=max(offset or 0,update_id+1)
        except KeyboardInterrupt:
            print("[оператор] остановлен владельцем")
            return
        except Exception:
            print("[оператор] временная ошибка связи; повтор через 5 секунд")
            time.sleep(5)

def main():
    if not BOT_TOKEN: raise SystemExit("Нужен TELEGRAM_BOT_TOKEN")
    if BOT_MODE=="polling":
        run_polling()
        return
    if not WEBHOOK_SECRET: raise SystemExit("Для режима webhook нужен TELEGRAM_WEBHOOK_SECRET")
    ThreadingHTTPServer(("0.0.0.0",PORT),make_handler()).serve_forever()

if __name__=="__main__": main()
