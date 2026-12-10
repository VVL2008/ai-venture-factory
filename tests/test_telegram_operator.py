import importlib.util
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location(
    "telegram_operator", Path(__file__).parents[1] / "operator" / "telegram_bot.py"
)
bot = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bot)


class BotTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "operator.sqlite3"
        self.db = bot.connect_db(self.db_path)
        self.old = {
            "privacy": bot.PRIVACY_URL,
            "owner": bot.OWNER_CHAT_ID,
            "approved": bot.PD_COMPLIANCE_APPROVED,
            "localized": bot.DB_LOCALIZATION_CONFIRMED,
            "crossborder": bot.CROSS_BORDER_REVIEWED,
            "rkn": bot.RKN_NOTICE_REVIEWED,
            "retention": bot.RETENTION_DAYS,
            "version": bot.POLICY_VERSION,
        }
        bot.PRIVACY_URL = "https://example.org/privacy"
        bot.OWNER_CHAT_ID = "999"
        bot.PD_COMPLIANCE_APPROVED = True
        bot.DB_LOCALIZATION_CONFIRMED = True
        bot.CROSS_BORDER_REVIEWED = True
        bot.RKN_NOTICE_REVIEWED = True
        bot.RETENTION_DAYS = 90
        bot.POLICY_VERSION = "test-v1"
        bot.PENDING_CONSENTS.clear()
        bot.BACKUP_REQUESTS.clear()
        bot.RATE_LIMIT.clear()

    def tearDown(self):
        bot.PRIVACY_URL = self.old["privacy"]
        bot.OWNER_CHAT_ID = self.old["owner"]
        bot.PD_COMPLIANCE_APPROVED = self.old["approved"]
        bot.DB_LOCALIZATION_CONFIRMED = self.old["localized"]
        bot.CROSS_BORDER_REVIEWED = self.old["crossborder"]
        bot.RKN_NOTICE_REVIEWED = self.old["rkn"]
        bot.RETENTION_DAYS = self.old["retention"]
        bot.POLICY_VERSION = self.old["version"]
        bot.PENDING_CONSENTS.clear()
        bot.BACKUP_REQUESTS.clear()
        bot.RATE_LIMIT.clear()
        self.db.close()
        self.tmp.cleanup()

    def update(self, n, text="/start", chat=101, kind="private"):
        return bot.handle_update({
            "update_id": n,
            "message": {"chat": {"id": chat, "type": kind}, "text": text},
        }, self.db)

    def pending_texts(self, chat=None):
        if chat is None:
            rows = self.db.execute("SELECT text FROM outbox WHERE status='pending' ORDER BY id").fetchall()
        else:
            rows = self.db.execute("SELECT text FROM outbox WHERE status='pending' AND chat_id=? ORDER BY id", (chat,)).fetchall()
        return [row["text"] for row in rows]

    def apply_request(self, base, volume="301–500"):
        values = [
            "Оставить заявку", "Согласен", "Клиент", "Пропустить",
            volume, "Дубли и артикулы", "Разово",
        ]
        for n, value in enumerate(values, base):
            self.update(n, value)

    def test_intake_requires_all_compliance_switches(self):
        bot.PD_COMPLIANCE_APPROVED = False
        self.update(1, "Оставить заявку")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM clients").fetchone()[0], 0)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM requests").fetchone()[0], 0)
        self.assertIn("временно выключен", self.pending_texts()[-1])
        bot.PD_COMPLIANCE_APPROVED = True
        bot.DB_LOCALIZATION_CONFIRMED = False
        self.assertFalse(bot.intake_is_enabled())

    def test_no_database_record_before_separate_consent(self):
        self.update(2, "Оставить заявку")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM clients").fetchone()[0], 0)
        self.update(3, "Согласен")
        row = self.db.execute("SELECT state,consent_version,consent_text FROM clients").fetchone()
        self.assertEqual(row["state"], "name")
        self.assertEqual(row["consent_version"], "test-v1")
        self.assertIn("Согласие", row["consent_text"])

    def test_declined_consent_creates_no_client(self):
        self.update(4, "Оставить заявку")
        self.update(5, "Не согласен")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM clients").fetchone()[0], 0)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM requests").fetchone()[0], 0)

    def test_catalog_flow_and_standard_tariff(self):
        self.apply_request(10)
        row = self.db.execute("SELECT * FROM requests").fetchone()
        self.assertEqual(row["status"], "standard_quote")
        self.assertEqual(row["volume"], "301–500")
        self.assertEqual(row["consent_version"], "test-v1")
        self.assertTrue(any("900 ₽" in text and "2 рабочих дней" in text for text in self.pending_texts(101)))
        self.assertTrue(any("Новая заявка №1" in text for text in self.pending_texts(999)))

    def test_large_catalog_goes_to_manual_review(self):
        self.apply_request(20, "501–1000")
        row = self.db.execute("SELECT status FROM requests").fetchone()
        self.assertEqual(row["status"], "manual_review")
        self.assertTrue(any("индивидуальной оценке" in text for text in self.pending_texts(101)))

    def test_invalid_choice_does_not_advance_state(self):
        self.update(30, "Оставить заявку")
        self.update(31, "Согласен")
        self.update(32, "Клиент")
        self.update(33, "Пропустить")
        self.update(34, "примерно 500")
        row = self.db.execute("SELECT state FROM clients WHERE chat_id=101").fetchone()
        self.assertEqual(row["state"], "volume")
        self.assertTrue(any("кнопками" in text for text in self.pending_texts(101)))

    def test_question_requires_consent_and_notifies_owner(self):
        self.update(40, "Задать вопрос")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM clients").fetchone()[0], 0)
        self.update(41, "Согласен")
        self.update(42, "Как передать тестовый файл?")
        row = self.db.execute("SELECT kind,status,consent_version FROM requests").fetchone()
        self.assertEqual(tuple(row), ("question", "question_new", "test-v1"))
        self.assertTrue(any("Новый вопрос №1" in text for text in self.pending_texts(999)))

    def test_invoice_and_order_state_machine(self):
        self.apply_request(50)
        self.update(60, "Запросить счёт")
        self.assertEqual(self.db.execute("SELECT status FROM requests").fetchone()[0], "invoice_requested")
        self.update(61, "/invoice_issued 1", chat=999)
        self.assertEqual(self.db.execute("SELECT status FROM requests").fetchone()[0], "invoice_issued")
        self.update(62, "/paid 1", chat=999)
        self.assertEqual(self.db.execute("SELECT status FROM requests").fetchone()[0], "paid")
        self.update(63, "/start_work 1", chat=999)
        self.update(64, "/delivered 1", chat=999)
        self.update(65, "/complete 1", chat=999)
        self.assertEqual(self.db.execute("SELECT status FROM requests").fetchone()[0], "completed")
        count = self.db.execute("SELECT COUNT(*) FROM audit WHERE request_id=1").fetchone()[0]
        self.assertGreaterEqual(count, 5)

    def test_non_owner_cannot_change_status(self):
        self.apply_request(70)
        self.update(80, "/paid 1", chat=101)
        self.assertEqual(self.db.execute("SELECT status FROM requests").fetchone()[0], "standard_quote")

    def test_duplicate_update_is_idempotent(self):
        self.assertTrue(self.update(90, "/start"))
        self.assertFalse(self.update(90, "/start"))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0], 1)

    def test_group_messages_are_ignored(self):
        self.update(100, "/start", kind="group")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0], 0)

    def test_delete_removes_client_requests_and_audit(self):
        self.apply_request(110)
        self.update(120, "Удалить мои данные")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM clients").fetchone()[0], 0)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM requests").fetchone()[0], 0)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM audit").fetchone()[0], 0)
        self.assertTrue(any("удалены" in text for text in self.pending_texts(101)))

    def test_outbox_retry_and_payload_scrubbing(self):
        bot.queue_message(self.db, 101, "тестовое уведомление")
        with patch.object(bot, "telegram_call", side_effect=[RuntimeError("network"), {"message_id": 1}]) as api:
            bot.flush_outbox(self.db)
            row = self.db.execute("SELECT status,attempts FROM outbox").fetchone()
            self.assertEqual((row["status"], row["attempts"]), ("pending", 1))
            self.db.execute("UPDATE outbox SET next_attempt_at=0")
            self.db.commit()
            bot.flush_outbox(self.db)
        row = self.db.execute("SELECT status,chat_id,text FROM outbox").fetchone()
        self.assertEqual((row["status"], row["chat_id"], row["text"]), ("sent", 0, ""))
        self.assertEqual(api.call_count, 2)

    def test_backup_creates_private_file(self):
        bot.DB_PATH = self.db_path
        path = Path(bot.create_backup())
        self.assertTrue(path.exists())
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_migration_from_previous_schema(self):
        old = Path(self.tmp.name) / "old.sqlite3"
        db = sqlite3.connect(old)
        db.executescript("""
        CREATE TABLE clients(chat_id INTEGER PRIMARY KEY,state TEXT NOT NULL DEFAULT 'idle',
        consent_at INTEGER,name TEXT,volume TEXT,problem TEXT,frequency TEXT,created_at INTEGER NOT NULL,updated_at INTEGER NOT NULL);
        CREATE TABLE requests(id INTEGER PRIMARY KEY AUTOINCREMENT,chat_id INTEGER NOT NULL,name TEXT,volume TEXT,
        problem TEXT,frequency TEXT,status TEXT NOT NULL DEFAULT 'new',created_at INTEGER NOT NULL);
        """)
        db.commit()
        db.close()
        migrated = bot.connect_db(old)
        client_cols = {r["name"] for r in migrated.execute("PRAGMA table_info(clients)")}
        request_cols = {r["name"] for r in migrated.execute("PRAGMA table_info(requests)")}
        self.assertIn("consent_version", client_cols)
        self.assertIn("consent_text", client_cols)
        self.assertIn("consent_version", request_cols)
        self.assertIn("updated_at", request_cols)
        migrated.close()

    def test_status_transition_rejects_skipping_payment(self):
        self.apply_request(130)
        ok, message = bot.change_status(self.db, 1, "in_progress", "owner")
        self.assertFalse(ok)
        self.assertIn("запрещён", message)

    def test_polling_advances_offset_and_stops_cleanly(self):
        sample = {"update_id": 141, "message": {"chat": {"id": 101, "type": "private"}, "text": "/myid"}}
        with patch.object(bot, "connect_db", return_value=self.db), \
             patch.object(bot, "telegram_call", side_effect=[[sample], KeyboardInterrupt()]) as api, \
             patch.object(bot, "handle_update") as handler, \
             patch.object(bot, "flush_outbox"):
            bot.run_polling()
        handler.assert_called_once_with(sample, self.db)
        self.assertEqual(api.call_args_list[1].args[1]["offset"], 142)


if __name__ == "__main__":
    unittest.main()
