import importlib.util
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

spec=importlib.util.spec_from_file_location("telegram_operator",Path(__file__).parents[1]/"operator"/"telegram_bot.py")
bot=importlib.util.module_from_spec(spec); spec.loader.exec_module(bot)

class BotTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(); self.db=bot.connect_db(Path(self.tmp.name)/"test.sqlite3")
  self.old={k:getattr(bot,k) for k in ["PRIVACY_URL","OWNER_CHAT_ID","PD_COMPLIANCE_APPROVED","DB_LOCALIZATION_CONFIRMED","CROSS_BORDER_REVIEWED","RKN_NOTICE_REVIEWED","RETENTION_DAYS","POLICY_VERSION","DB_PATH"]}
  bot.PRIVACY_URL="https://example.org/privacy"; bot.OWNER_CHAT_ID="999"; bot.PD_COMPLIANCE_APPROVED=True
  bot.DB_LOCALIZATION_CONFIRMED=True; bot.CROSS_BORDER_REVIEWED=True; bot.RKN_NOTICE_REVIEWED=True
  bot.RETENTION_DAYS=90; bot.POLICY_VERSION="test-v1"
  bot.PENDING_CONSENTS.clear(); bot.BACKUP_REQUESTS.clear(); bot.RATE_LIMIT.clear()
 def tearDown(self):
  for k,v in self.old.items(): setattr(bot,k,v)
  bot.PENDING_CONSENTS.clear(); bot.BACKUP_REQUESTS.clear(); bot.RATE_LIMIT.clear()
  self.db.close(); self.tmp.cleanup()
 def update(self,n,text,chat=101,kind="private"):
  return bot.handle_update({"update_id":n,"message":{"chat":{"id":chat,"type":kind},"text":text}},self.db)
 def texts(self,chat=None):
  q="SELECT text FROM outbox WHERE status='pending'"; args=()
  if chat is not None: q+=" AND chat_id=?"; args=(chat,)
  return [r["text"] for r in self.db.execute(q,args)]
 def lead(self,n,volume="301–500"):
  for i,t in enumerate(["Оставить заявку","Согласен","Клиент","Пропустить",volume,"Дубли и артикулы","Разово"]): self.update(n+i,t)
 def test_intake_blocked_until_all_flags(self):
  bot.PD_COMPLIANCE_APPROVED=False; self.update(1,"Оставить заявку")
  self.assertEqual(self.db.execute("SELECT COUNT(*) FROM clients").fetchone()[0],0)
  self.assertEqual(self.db.execute("SELECT COUNT(*) FROM requests").fetchone()[0],0)
  self.assertIn("временно выключен",self.texts()[-1])
  bot.PD_COMPLIANCE_APPROVED=True; bot.CROSS_BORDER_REVIEWED=False
  self.assertFalse(bot.intake_is_enabled())
 def test_consent_is_separate_and_versioned(self):
  self.update(2,"Оставить заявку"); self.assertEqual(self.db.execute("SELECT COUNT(*) FROM clients").fetchone()[0],0)
  self.update(3,"Согласен"); r=self.db.execute("SELECT state,consent_version,consent_text FROM clients").fetchone()
  self.assertEqual(r["state"],"name"); self.assertEqual(r["consent_version"],"test-v1")
  self.assertIn("Подтверждаете отдельное согласие",r["consent_text"])
 def test_decline_creates_no_record(self):
  self.update(4,"Оставить заявку"); self.update(5,"Не согласен")
  self.assertEqual(self.db.execute("SELECT COUNT(*) FROM clients").fetchone()[0],0)
 def test_standard_lead_and_owner_notification(self):
  self.lead(10); r=self.db.execute("SELECT status,volume,consent_version FROM requests").fetchone()
  self.assertEqual(tuple(r),("standard_quote","301–500","test-v1"))
  self.assertTrue(any("900 ₽" in t and "2 рабочих дней" in t for t in self.texts(101)))
  self.assertTrue(any("Новая заявка №1" in t for t in self.texts(999)))
 def test_large_lead_manual_review(self):
  self.lead(20,"501–1000"); self.assertEqual(self.db.execute("SELECT status FROM requests").fetchone()[0],"manual_review")
 def test_invalid_button_does_not_advance(self):
  for i,t in enumerate(["Оставить заявку","Согласен","Клиент","Пропустить","примерно 500"]): self.update(30+i,t)
  self.assertEqual(self.db.execute("SELECT state FROM clients").fetchone()[0],"volume")
  self.assertTrue(any("кнопками" in t for t in self.texts(101)))
 def test_public_question_button_opens_faq_without_collecting_data(self):
  self.update(40,"Задать вопрос")
  self.assertIn("общий вопрос",self.texts(101)[-1])
  self.assertEqual(self.db.execute("SELECT COUNT(*) FROM clients").fetchone()[0],0)
  self.assertEqual(self.db.execute("SELECT COUNT(*) FROM requests").fetchone()[0],0)
 def test_public_faq_answers_direct_text_without_persisting_it(self):
  self.update(41,"Хочу проверить каталог на 100 товаров. Как оформить заказ?")
  self.assertIn("нажмите «Оставить заявку»",self.texts(101)[-1])
  self.assertEqual(self.db.execute("SELECT COUNT(*) FROM clients").fetchone()[0],0)
  self.assertEqual(self.db.execute("SELECT COUNT(*) FROM requests").fetchone()[0],0)
 def test_public_faq_price_and_scope(self):
  self.assertIn("900 ₽",bot.public_faq_answer("Сколько стоит проверка?"))
  self.assertIn("Автоматического объединения",bot.public_faq_answer("Объединяются ли похожие товары?"))
 def test_public_faq_does_not_save_free_text(self):
  question="Сколько стоит проверка каталога?"
  self.update(42,question)
  self.assertIn("900 ₽",self.texts(101)[-1])
  self.assertEqual(self.db.execute("SELECT COUNT(*) FROM clients").fetchone()[0],0)
  self.assertEqual(self.db.execute("SELECT COUNT(*) FROM requests").fetchone()[0],0)
 def test_order_state_machine(self):
  self.lead(50); self.update(60,"Запросить счёт")
  self.assertEqual(self.db.execute("SELECT status FROM requests").fetchone()[0],"invoice_requested")
  for i,cmd in enumerate(["/invoice_issued 1","/paid 1","/start_work 1","/delivered 1","/complete 1"],61): self.update(i,cmd,999)
  self.assertEqual(self.db.execute("SELECT status FROM requests").fetchone()[0],"completed")
  self.assertGreaterEqual(self.db.execute("SELECT COUNT(*) FROM audit").fetchone()[0],5)
 def test_non_owner_cannot_change_status(self):
  self.lead(70); self.update(80,"/paid 1",101)
  self.assertEqual(self.db.execute("SELECT status FROM requests").fetchone()[0],"standard_quote")
 def test_duplicate_updates_are_idempotent(self):
  self.assertTrue(self.update(90,"/start")); self.assertFalse(self.update(90,"/start"))
  self.assertEqual(self.db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0],1)
 def test_group_messages_ignored(self):
  self.update(100,"/start",kind="group")
  self.assertEqual(self.db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0],0)
 def test_delete_removes_user_data(self):
  self.lead(110); self.update(120,"Удалить мои данные")
  self.assertEqual(self.db.execute("SELECT COUNT(*) FROM clients").fetchone()[0],0)
  self.assertEqual(self.db.execute("SELECT COUNT(*) FROM requests").fetchone()[0],0)
  self.assertEqual(self.db.execute("SELECT COUNT(*) FROM audit").fetchone()[0],0)
 def test_outbox_retry_and_payload_scrub(self):
  bot.queue_message(self.db,101,"тест")
  with patch.object(bot,"telegram_call",side_effect=[RuntimeError("network"),{"message_id":4}]) as api:
   bot.flush_outbox(self.db)
   self.assertEqual(tuple(self.db.execute("SELECT status,attempts FROM outbox").fetchone()),("pending",1))
   self.db.execute("UPDATE outbox SET next_attempt_at=0"); self.db.commit(); bot.flush_outbox(self.db)
  r=self.db.execute("SELECT status,chat_id,text FROM outbox").fetchone()
  self.assertEqual((r["status"],r["chat_id"],r["text"]),("sent",0,"")); self.assertEqual(api.call_count,2)
 def test_backup_permissions(self):
  bot.DB_PATH=Path(self.tmp.name)/"backup-source.sqlite3"; p=Path(bot.create_backup())
  self.assertTrue(p.exists()); self.assertEqual(p.stat().st_mode&0o777,0o600)
 def test_previous_schema_migrates(self):
  p=Path(self.tmp.name)/"old.sqlite3"; d=sqlite3.connect(p)
  d.executescript("CREATE TABLE clients(chat_id INTEGER PRIMARY KEY,state TEXT,consent_at INTEGER,name TEXT,volume TEXT,problem TEXT,frequency TEXT,created_at INTEGER,updated_at INTEGER); CREATE TABLE requests(id INTEGER PRIMARY KEY,chat_id INTEGER,name TEXT,volume TEXT,problem TEXT,frequency TEXT,status TEXT,created_at INTEGER);")
  d.close(); migrated=bot.connect_db(p)
  cc={r["name"] for r in migrated.execute("PRAGMA table_info(clients)")}; rc={r["name"] for r in migrated.execute("PRAGMA table_info(requests)")}
  self.assertIn("consent_version",cc); self.assertIn("kind",rc); self.assertIn("updated_at",rc); migrated.close()
 def test_cannot_skip_payment_stage(self):
  self.lead(130); ok,msg=bot.change_status(self.db,1,"in_progress","owner")
  self.assertFalse(ok); self.assertIn("запрещён",msg)
 def test_polling_advances_offset(self):
  sample={"update_id":141,"message":{"chat":{"id":101,"type":"private"},"text":"/myid"}}
  with patch.object(bot,"connect_db",return_value=self.db),patch.object(bot,"telegram_call",side_effect=[[sample],KeyboardInterrupt()]) as api,patch.object(bot,"handle_update") as handler,patch.object(bot,"flush_outbox"):
   bot.run_polling()
  handler.assert_called_once_with(sample,self.db); self.assertEqual(api.call_args_list[1].args[1]["offset"],142)

 def test_ai_question_draft_is_off_by_default(self):
  self.assertFalse(bot.queue_ai_question_draft(self.db,999,1,"Как проверить каталог?"))
  self.assertEqual(self.db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0],0)
 def test_ai_question_draft_goes_only_to_owner(self):
  import sys
  sys.path.insert(0,str(Path(__file__).parents[1]/"operator"))
  from ai_operator import AIDraft
  with patch.dict("os.environ",{"AI_ENABLED":"1","AI_DATA_TRANSFER_REVIEWED":"1","AI_QUESTION_DRAFTS_ENABLED":"1"}):
   with patch("ai_operator.draft_customer_answer",return_value=AIDraft("Проверьте файл.",True,"Проверка владельца")):
    self.assertTrue(bot.queue_ai_question_draft(self.db,999,7,"Как проверить каталог?"))
  row=self.db.execute("SELECT chat_id,text FROM outbox").fetchone()
  self.assertEqual(row["chat_id"],999)
  self.assertIn("НЕ ОТПРАВЛЕН КЛИЕНТУ",row["text"])
  self.assertIn("/reply 7",row["text"])
 def test_ai_question_with_personal_data_never_reaches_model(self):
  import sys
  sys.path.insert(0,str(Path(__file__).parents[1]/"operator"))
  with patch.dict("os.environ",{"AI_ENABLED":"1","AI_DATA_TRANSFER_REVIEWED":"1","AI_QUESTION_DRAFTS_ENABLED":"1"}):
   with patch("ai_operator.draft_customer_answer",side_effect=AssertionError("API must not be called")):
    self.assertFalse(bot.queue_ai_question_draft(self.db,999,8,"Мой телефон +7 999 123-45-67"))
  self.assertIn("AI-черновик",self.texts(999)[0])

if __name__=="__main__": unittest.main()
