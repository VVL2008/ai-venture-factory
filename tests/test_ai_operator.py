import json
import sys
import unittest
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "operator"))
import ai_operator
from ai_operator import (
    AIInputRejected, AIOutputRejected, draft_customer_answer,
    draft_catalog_report, review_quality,
)

class AIOperatorTests(unittest.TestCase):
    @patch("ai_operator.complete")
    def test_customer_answer_is_owner_draft(self, complete):
        complete.return_value = json.dumps({
            "answer": "Сервис проверяет дубли и цены.",
            "needs_human": False,
            "reason": ""
        }, ensure_ascii=False)
        result = draft_customer_answer("Какие ошибки вы находите?")
        self.assertIn("дубли", result.text)
        self.assertTrue(result.needs_human)
        complete.assert_called_once()

    @patch("ai_operator.complete")
    def test_personal_data_is_blocked_before_api(self, complete):
        with self.assertRaises(AIInputRejected):
            draft_customer_answer("Позвоните мне +7 999 123-45-67")
        complete.assert_not_called()

    @patch("ai_operator.complete")
    def test_catalog_report_uses_only_aggregate_metrics(self, complete):
        complete.return_value = json.dumps({
            "report": "Проверено 120 товаров.",
            "limitations": "Похожие позиции нужно проверить.",
            "needs_human": False
        }, ensure_ascii=False)
        result = draft_catalog_report({"products": 120, "duplicates": 4, "errors": 2})
        self.assertTrue(result.needs_human)
        prompt = complete.call_args.args[0]
        self.assertIn('"products": 120', prompt)
        self.assertNotIn("название клиента", prompt)

    def test_raw_rows_and_unknown_metrics_are_rejected(self):
        with self.assertRaises(AIInputRejected):
            draft_catalog_report({"products": 4, "rows": [{"name": "товар"}]})
        with self.assertRaises(AIInputRejected):
            draft_catalog_report({"products": -1})

    @patch("ai_operator.complete")
    def test_quality_review_cannot_override_human_gate(self, complete):
        complete.return_value = json.dumps({
            "review": "Нужна выборочная проверка.",
            "risks": ["Проверить спорные совпадения."],
            "human_review_required": False
        }, ensure_ascii=False)
        result = review_quality(
            {"products": 50, "duplicates": 1},
            [{"check": "структура файла", "passed": True, "note": "OK"}]
        )
        self.assertTrue(result.needs_human)

    @patch("ai_operator.complete")
    def test_invalid_model_output_is_rejected(self, complete):
        complete.return_value = "Не JSON"
        with self.assertRaises(AIOutputRejected):
            draft_customer_answer("Как работает услуга?")

if __name__ == "__main__":
    unittest.main()
