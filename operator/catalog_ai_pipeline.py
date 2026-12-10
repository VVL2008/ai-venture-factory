"""Локальный конвейер анализа уже обработанного XLSX.

Получает на вход результат catalog_processor.py. Содержимое строк и названия
товаров не передаются модели: AI получает только агрегированные счётчики и
результаты детерминированных проверок. По умолчанию AI отключён.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "operator"))

REQUIRED_SHEETS = ("Каталог", "Дубликаты", "Ошибки", "Похожие товары")
ERROR_MARKERS = ("#REF!", "#DIV/0!", "#VALUE!", "#NAME?", "#N/A")


class CatalogQualityError(ValueError):
    pass


def _nonempty_rows(sheet) -> list[tuple[Any, ...]]:
    rows = []
    for row in sheet.iter_rows(values_only=True):
        if any(value is not None and str(value).strip() for value in row):
            rows.append(tuple(row))
    return rows


def inspect_processed_workbook(path: str | Path) -> tuple[dict[str, int], list[dict[str, Any]]]:
    """Читает только готовый файл-результат, строит безопасную сводку и QA."""
    try:
        from openpyxl import load_workbook
    except ImportError:
        raise CatalogQualityError("Для анализа XLSX установи openpyxl.") from None

    file_path = Path(path)
    if not file_path.is_file() or file_path.suffix.lower() != ".xlsx":
        raise CatalogQualityError("Нужен существующий XLSX-файл результата.")
    if file_path.stat().st_size > 20 * 1024 * 1024:
        raise CatalogQualityError("Файл результата превышает 20 МБ.")

    try:
        workbook = load_workbook(file_path, read_only=True, data_only=False)
    except Exception:
        raise CatalogQualityError("Не удалось прочитать XLSX-результат.") from None

    try:
        names = set(workbook.sheetnames)
        checks: list[dict[str, Any]] = []
        for name in REQUIRED_SHEETS:
            checks.append({
                "check": "Лист «" + name + "» присутствует",
                "passed": name in names,
                "note": "",
            })
        if any(name not in names for name in REQUIRED_SHEETS):
            raise CatalogQualityError("В результате отсутствует один или несколько обязательных листов.")

        rows = {name: _nonempty_rows(workbook[name]) for name in REQUIRED_SHEETS}
        for name in REQUIRED_SHEETS:
            checks.append({
                "check": "Лист «" + name + "» содержит заголовок",
                "passed": bool(rows[name]),
                "note": "",
            })
        if not rows["Каталог"]:
            raise CatalogQualityError("Лист «Каталог» пуст: отчёт не сформирован.")

        metrics = {
            "products": max(0, len(rows["Каталог"]) - 1),
            "duplicates": max(0, len(rows["Дубликаты"]) - 1),
            "errors": max(0, len(rows["Ошибки"]) - 1),
            "similar_pairs": max(0, len(rows["Похожие товары"]) - 1),
        }
        formula_errors = 0
        for name in REQUIRED_SHEETS:
            for row in rows[name]:
                for value in row:
                    if isinstance(value, str) and any(marker in value for marker in ERROR_MARKERS):
                        formula_errors += 1
        checks.append({
            "check": "В ячейках нет известных ошибок формул",
            "passed": formula_errors == 0,
            "note": "",
        })
        checks.append({
            "check": "Число обработанных товаров не превышает 200000",
            "passed": metrics["products"] <= 200000,
            "note": "",
        })
        return metrics, checks
    finally:
        workbook.close()


def create_assessment(path: str | Path) -> dict[str, Any]:
    metrics, checks = inspect_processed_workbook(path)
    result: dict[str, Any] = {
        "metrics": metrics,
        "checks": checks,
        "quality_passed": all(item["passed"] for item in checks),
        "ai_enabled": False,
        "ai_quality_review": None,
        "ai_report": None,
    }
    # Жёсткий запрет: AI не должен «исправлять» провал локальных проверок.
    if not result["quality_passed"]:
        result["blocking_reason"] = "Локальные проверки не пройдены; AI-отчёт не создаётся."
        return result

    try:
        from feature_flags import FeatureFlags
        FeatureFlags.from_env().require("ai")
        from ai_operator import draft_catalog_report, review_quality
        # В модель уходят только четыре целых счётчика и безопасные статусы проверок.
        safe_checks = [
            {"check": item["check"], "passed": item["passed"], "note": ""}
            for item in checks
        ]
        quality = review_quality(metrics, safe_checks)
        report = draft_catalog_report(metrics)
        result["ai_enabled"] = True
        result["ai_quality_review"] = quality.text
        result["ai_report"] = report.text
    except Exception as exc:
        # Не записываем текст исключения, ключи, запросы или данные клиента в отчёт.
        result["ai_error"] = type(exc).__name__
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="AI-аналитика готового результата КаталогПрофи")
    parser.add_argument("result_xlsx", help="Путь к готовому XLSX после catalog_processor.py")
    parser.add_argument("--out", default="", help="Путь для текстового отчёта")
    args = parser.parse_args()
    try:
        assessment = create_assessment(args.result_xlsx)
    except CatalogQualityError as exc:
        print("ОШИБКА ПРОВЕРКИ: " + str(exc), file=sys.stderr)
        return 2

    lines = [
        "# Проверка качества КаталогПрофи",
        "",
        "## Локальная статистика",
        *[f"- {key}: {value}" for key, value in assessment["metrics"].items()],
        "",
        "## Детерминированные проверки",
        *[f"- {'ПРОЙДЕНА' if x['passed'] else 'ОШИБКА'}: {x['check']}" for x in assessment["checks"]],
        "",
        "## AI-анализ",
    ]
    if assessment["ai_enabled"]:
        lines += [
            "### Контроль качества (черновик)",
            assessment["ai_quality_review"] or "",
            "",
            "### Отчёт (черновик)",
            assessment["ai_report"] or "",
            "",
            "AI-результат требует проверки владельцем.",
        ]
    else:
        lines.append("AI отключён или недоступен. Локальная проверка выполнена; модель не вызывалась.")
        if assessment.get("blocking_reason"):
            lines.append(assessment["blocking_reason"])
        if assessment.get("ai_error"):
            lines.append("Причина: " + assessment["ai_error"])
    output = "\n".join(lines) + "\n"
    if args.out:
        Path(args.out).write_text(output, encoding="utf-8")
    print(output)
    return 0 if assessment["quality_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
