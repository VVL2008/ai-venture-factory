import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "operator"))
from catalog_ai_pipeline import CatalogQualityError, create_assessment, inspect_processed_workbook


def make_workbook(path, omit=None, formula_error=False):
    from openpyxl import Workbook
    wb = Workbook()
    first = wb.active
    first.title = "Каталог"
    first.append(["Артикул", "Название", "Цена"])
    first.append(["SKU-1", "Тестовый товар", 100])
    if formula_error:
        first["C2"] = "#REF!"
    for name in ("Дубликаты", "Ошибки", "Похожие товары"):
        if name == omit:
            continue
        ws = wb.create_sheet(name)
        ws.append(["Поле", "Описание"])
        if name == "Дубликаты":
            ws.append(["SKU-1", "Повтор"])
        if name == "Ошибки":
            ws.append(["Цена", "Отсутствует"])
        if name == "Похожие товары":
            ws.append(["SKU-1", "Проверить вручную"])
    wb.save(path)
    wb.close()


class CatalogAIPipelineTests(unittest.TestCase):
    def tearDown(self):
        for key in ("AI_ENABLED", "AI_DATA_TRANSFER_REVIEWED"):
            os.environ.pop(key, None)

    def test_extracts_only_aggregate_counts(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "result.xlsx"
            make_workbook(path)
            metrics, checks = inspect_processed_workbook(path)
        self.assertEqual(metrics, {"products": 1, "duplicates": 1, "errors": 1, "similar_pairs": 1})
        self.assertTrue(all(x["passed"] for x in checks))

    def test_ai_stays_off_by_default(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "result.xlsx"
            make_workbook(path)
            result = create_assessment(path)
        self.assertTrue(result["quality_passed"])
        self.assertFalse(result["ai_enabled"])
        self.assertIsNone(result["ai_report"])

    def test_failed_local_quality_blocks_ai(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "result.xlsx"
            make_workbook(path, formula_error=True)
            with patch.dict(os.environ, {"AI_ENABLED": "1", "AI_DATA_TRANSFER_REVIEWED": "1"}):
                result = create_assessment(path)
        self.assertFalse(result["quality_passed"])
        self.assertIsNone(result["ai_report"])

    def test_missing_required_sheet_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "result.xlsx"
            make_workbook(path, omit="Ошибки")
            with self.assertRaises(CatalogQualityError):
                inspect_processed_workbook(path)

    def test_ai_gets_aggregates_and_checks_only(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "result.xlsx"
            make_workbook(path)
            with patch.dict(os.environ, {"AI_ENABLED": "1", "AI_DATA_TRANSFER_REVIEWED": "1"}):
                with patch("ai_operator.review_quality") as quality, patch("ai_operator.draft_catalog_report") as report:
                    quality.return_value.text = "Риски проверены."
                    report.return_value.text = "Черновик отчёта."
                    result = create_assessment(path)
        self.assertTrue(result["ai_enabled"])
        self.assertIn("Риски", result["ai_quality_review"])
        self.assertIn("Черновик", result["ai_report"])
        self.assertEqual(quality.call_args.args[0], {"products": 1, "duplicates": 1, "errors": 1, "similar_pairs": 1})
        self.assertNotIn("Тестовый товар", repr(quality.call_args.args))


if __name__ == "__main__":
    unittest.main()
