import importlib.util
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
SPEC=importlib.util.spec_from_file_location("telegram_operator",Path(__file__).parents[1]/"operator"/"telegram_bot.py")
bot=importlib.util.module_from_spec(SPEC); SPEC.loader.exec_module(bot)
class BotTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(); self.db=bot.connect_db(Path(self.tmp.name)/"test.sqlite3")
  self.sent=[]; self.original=bot.send_message; self.old_privacy=bot.PRIVACY_URL; self.old_owner=bot.OWNER_CHAT_ID; self.old_gate=bot.PD_COMPLIANCE_APPROVED; self.old_policy_version=bot.POLICY_VERSION
  bot.PENDING_CONSENTS.clear(); bot.PRIVACY_URL="https://example.org/privacy"; bot.PD_COMPLIANCE_APPROVED=True; bot.POLICY_VERSION="test-v1"; bot.OWNER_CHAT_ID="999"
  bot.send_message=lambda chat_id,text,keyboard=None:self.sent.append((chat_id,text,keyboard))
 def tearDown(self):
  bot.send_message=self.original; bot.PRIVACY_URL=self.old_privacy; bot.OWNER_CHAT_ID=self.old_owner; bot.PD_COMPLIANCE_APPROVED=self.old_gate; bot.POLICY_VERSION=self.old_policy_version; bot.PENDING_CONSENTS.clear(); self.db.close(); self.tmp.cleanup()
 def update(self,n,text="/start",kind="private"):
  bot.handle_update({"update_id":n,"message":{"chat":{"id":101,"type":kind},"text":text}},self.db)
 def apply_request(self,base,volume):
  for n,t in enumerate(["Оставить заявку","Согласен","Клиент",volume,"Дубли и цены","Разово"],base): self.update(n,t)
 def test_intake_blocked_until_compliance_gate(self):
  bot.PD_COMPLIANCE_APPROVED=False
  self.update(1,"Оставить заявку")
  self.assertEqual(self.db.execute("SELECT COUNT(*) FROM clients").fetchone()[0],0)
  self.assertEqual(self.db.execute("SELECT COUNT(*) FROM requests").fetchone()[0],0)
  self.assertIn("пока отключён",self.sent[-1][1])
 def test_no_client_record_before_separate_consent(self):
  self.update(2,"Оставить заявку")
  self.assertEqual(self.db.execute("SELECT COUNT(*) FROM clients").fetchone()[0],0)
  self.update(3,"Согласен")
  self.assertEqual(self.db.execute("SELECT COUNT(*) FROM clients").fetchone()[0],1)
  self.assertEqual(self.db.execute("SELECT state FROM clients").fetchone()[0],"name")
  consent=self.db.execute("SELECT consent_version,consent_text FROM clients").fetchone()
  self.assertEqual(consent[0],"test-v1")
  self.assertIn("Согласны на обработку",consent[1])
 def test_myid_command(self):
  self.update(1,"/myid")
  self.assertIn("101",self.sent[-1][1])
 def test_polling_advances_offset_and_stops_cleanly(self):
  sample={"update_id":41,"message":{"chat":{"id":101,"type":"private"},"text":"/myid"}}
  with patch.object(bot,"telegram_call",side_effect=[[sample],KeyboardInterrupt()]) as api, patch.object(bot,"handle_update") as handler:
   bot.run_polling()
  handler.assert_called_once_with(sample)
  self.assertEqual(api.call_args_list[1].args[1]["offset"],42)
 def test_private_only(self):
  self.update(1,kind="group"); self.assertEqual(self.sent,[])
 def test_duplicate_update(self):
  self.update(2); self.update(2); self.assertEqual(len(self.sent),1)
 def test_consent_request_flow_and_approved_tariff(self):
  self.apply_request(3,"около 400")
  row=self.db.execute("SELECT status,volume FROM requests").fetchone()
  self.assertEqual(row,("standard_quote","около 400"))
  self.assertIn("900 ₽",self.sent[-1][1]); self.assertIn("2 рабочих дня",self.sent[-1][1])
  self.assertIn("не платёжная ссылка",self.sent[-1][1])
 def test_over_limit_goes_to_manual_review(self):
  self.apply_request(20,"750")
  row=self.db.execute("SELECT status FROM requests").fetchone()
  self.assertEqual(row[0],"manual_review")
  self.assertIn("ручную оценку",self.sent[-1][1])
 def test_unknown_volume_goes_to_manual_review(self):
  self.apply_request(30,"много")
  self.assertEqual(self.db.execute("SELECT status FROM requests").fetchone()[0],"manual_review")
 def test_manual_my_tax_invoice_and_payment_status(self):
  self.apply_request(60,"около 300")
  self.update(70,"Запросить счёт")
  self.assertEqual(self.db.execute("SELECT status FROM requests").fetchone()[0],"invoice_requested")
  self.assertTrue(any("Новый запрос счёта" in item[1] for item in self.sent))
  bot.handle_update({"update_id":71,"message":{"chat":{"id":999,"type":"private"},"text":"/invoice_issued 1"}},self.db)
  self.assertEqual(self.db.execute("SELECT status FROM requests").fetchone()[0],"invoice_issued")
  self.assertTrue(any("счёт выставлен через" in item[1] for item in self.sent))
  bot.handle_update({"update_id":72,"message":{"chat":{"id":999,"type":"private"},"text":"/paid 1"}},self.db)
  self.assertEqual(self.db.execute("SELECT status FROM requests").fetchone()[0],"paid")
 def test_no_consent_no_request(self):
  self.update(40,"Оставить заявку"); self.update(41,"Не согласен")
  self.assertEqual(self.db.execute("SELECT COUNT(*) FROM requests").fetchone()[0],0)
 def test_delete(self):
  self.update(50,"Оставить заявку"); self.update(51,"Согласен"); self.update(52,"/delete")
  self.assertEqual(self.db.execute("SELECT COUNT(*) FROM clients").fetchone()[0],0)
if __name__=="__main__": unittest.main()
