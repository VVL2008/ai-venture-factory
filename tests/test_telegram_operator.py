import importlib.util
import tempfile
import unittest
from pathlib import Path
SPEC=importlib.util.spec_from_file_location("telegram_operator",Path(__file__).parents[1]/"operator"/"telegram_bot.py")
bot=importlib.util.module_from_spec(SPEC); SPEC.loader.exec_module(bot)
class BotTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(); self.db=bot.connect_db(Path(self.tmp.name)/"test.sqlite3")
  self.sent=[]; self.original=bot.send_message; self.old_privacy=bot.PRIVACY_URL
  bot.PRIVACY_URL="https://example.org/privacy"
  bot.send_message=lambda chat_id,text,keyboard=None:self.sent.append((chat_id,text,keyboard))
 def tearDown(self):
  bot.send_message=self.original; bot.PRIVACY_URL=self.old_privacy; self.db.close(); self.tmp.cleanup()
 def update(self,n,text="/start",kind="private"):
  bot.handle_update({"update_id":n,"message":{"chat":{"id":101,"type":kind},"text":text}},self.db)
 def test_private_only(self):
  self.update(1,kind="group"); self.assertEqual(self.sent,[])
 def test_duplicate_update(self):
  self.update(2); self.update(2); self.assertEqual(len(self.sent),1)
 def test_consent_request_flow(self):
  for n,t in enumerate(["Оставить заявку","Согласен","Клиент","до 500","Дубли и цены","Разово"],3): self.update(n,t)
  self.assertEqual(self.db.execute("SELECT COUNT(*) FROM requests").fetchone()[0],1)
  self.assertIsNotNone(self.db.execute("SELECT consent_at FROM clients WHERE chat_id=101").fetchone()[0])
 def test_no_consent_no_request(self):
  self.update(10,"Оставить заявку"); self.update(11,"Не согласен")
  self.assertEqual(self.db.execute("SELECT COUNT(*) FROM requests").fetchone()[0],0)
 def test_delete(self):
  self.update(12,"Оставить заявку"); self.update(13,"Согласен"); self.update(14,"/delete")
  self.assertEqual(self.db.execute("SELECT COUNT(*) FROM clients").fetchone()[0],0)
if __name__=="__main__": unittest.main()
