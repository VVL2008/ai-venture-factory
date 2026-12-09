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
# Утверждённый владельцем пакет. Не является разрешением принимать оплату.
CATALOG_PRICE_500=900
CATALOG_MAX_ITEMS=500
CATALOG_DEADLINE_WORKDAYS=2
PRIVACY_URL=os.environ.get("PRIVACY_URL","").strip()
MENU=[["Узнать об услуге","Оставить заявку"],["Задать вопрос","Удалить мои данные"]]
CONSENT=("Для ответа на заявку бот сохранит ваш Telegram ID и ответы о задаче. "
"Не отправляйте пароли, данные третьих лиц и конфиденциальные каталоги. Политика: "+PRIVACY_URL+
"\nСогласны на обработку этих данных для ответа на ваш запрос?")

def connect_db(path=DB_PATH):
    path.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(path)
    db.execute("CREATE TABLE IF NOT EXISTS updates(update_id INTEGER PRIMARY KEY,created_at INTEGER NOT NULL)")
    db.execute("""CREATE TABLE IF NOT EXISTS clients(
      chat_id INTEGER PRIMARY KEY,state TEXT NOT NULL DEFAULT 'idle',consent_at INTEGER,
      name TEXT,volume TEXT,problem TEXT,frequency TEXT,created_at INTEGER NOT NULL,updated_at INTEGER NOT NULL)""")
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
    with urlopen(req,timeout=15) as response: result=json.loads(response.read().decode())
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
    if not row:
        db.execute("INSERT INTO clients(chat_id,state,created_at,updated_at) VALUES(?,?,?,?)",(chat_id,"idle",now,now))
        db.commit(); row=("idle",None,None,None,None,None)
    state,consent_at,name,volume,problem,frequency=row
    if text=="/start":
        send_message(chat_id,"Здравствуйте! Я помощник КаталогПрофи. Помогаю принять заявку на проверку Excel-каталога. Типовой пакет: до 500 товаров, 900 ₽, срок 2 рабочих дня после согласования файла и условий. Бот не принимает оплату. Нестандартные условия, возвраты и споры — владельцу.",MENU); return
    if text=="/privacy":
        send_message(chat_id,"Политика и контакты: "+PRIVACY_URL,MENU); return
    if text in ("Удалить мои данные","/delete"):
        db.execute("DELETE FROM requests WHERE chat_id=?",(chat_id,))
        db.execute("DELETE FROM clients WHERE chat_id=?",(chat_id,)); db.commit()
        send_message(chat_id,"Данные заявок и состояние диалога удалены из этой базы.",MENU); return
    if text=="/stop":
        db.execute("UPDATE clients SET state='idle',updated_at=? WHERE chat_id=?",(now,chat_id)); db.commit()
        send_message(chat_id,"Диалог остановлен. Для нового обращения отправьте /start.",MENU); return
    if text=="Узнать об услуге":
        send_message(chat_id,"Проверяем XLSX-каталоги: дубли артикулов, пропуски и ошибки цен, похожие товары. Похожие позиции не объединяются автоматически. Стандартный пакет: до 500 товаров — 900 ₽, срок 2 рабочих дня после согласования файла и условий. Оплата пока оформляется только владельцем вручную после проверки платёжного провайдера.",MENU); return
    if text=="Оставить заявку":
        if not PRIVACY_URL.startswith("https://"):
            send_message(chat_id,"Приём заявок временно не включён: владелец ещё не настроил опубликованное уведомление об обработке персональных данных.",MENU); return
        db.execute("UPDATE clients SET state='consent',updated_at=? WHERE chat_id=?",(now,chat_id)); db.commit()
        send_message(chat_id,CONSENT,[["Согласен","Не согласен"],["/stop"]]); return
    if state=="consent":
        if text=="Не согласен":
            db.execute("UPDATE clients SET state='idle',updated_at=? WHERE chat_id=?",(now,chat_id)); db.commit()
            send_message(chat_id,"Без согласия заявку не сохраняю.",MENU); return
        if text!="Согласен":
            send_message(chat_id,"Ответьте «Согласен» или «Не согласен».",[["Согласен","Не согласен"]]); return
        db.execute("UPDATE clients SET state='name',consent_at=?,updated_at=? WHERE chat_id=?",(now,now,chat_id)); db.commit()
        send_message(chat_id,"Как к вам обращаться? Можно указать имя или название компании."); return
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
        if standard:
            answer=(f"Заявка записана. По указанному объёму подходит стандартный пакет: до {CATALOG_MAX_ITEMS} товаров — {CATALOG_PRICE_500} ₽, срок {CATALOG_DEADLINE_WORKDAYS} рабочих дня. "
            "Это предварительное предложение, не подтверждение заказа и не платёжная ссылка. Владелец проверит задачу и согласует безопасную передачу файла. Оплата ботом отключена.")
        else:
            answer="Заявка записана и передана на ручную оценку: стандартный тариф действует только для каталога до 500 товаров с понятным объёмом. Цена и срок будут согласованы владельцем. Бот не принимает оплату."
        send_message(chat_id,answer,MENU); return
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

def main():
    if not BOT_TOKEN or not WEBHOOK_SECRET: raise SystemExit("Нужны TELEGRAM_BOT_TOKEN и TELEGRAM_WEBHOOK_SECRET")
    ThreadingHTTPServer(("0.0.0.0",PORT),make_handler()).serve_forever()

if __name__=="__main__": main()
