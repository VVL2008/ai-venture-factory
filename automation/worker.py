#!/usr/bin/env python3
"""Безопасный облачный исполнитель задач AI Venture Factory.
Исполняет только явно разрешённые проверки из tasks.json.
Не запускает произвольные команды, не обращается к секретам,
не отправляет сообщения, не совершает платежи и не меняет файлы проекта.
"""
from __future__ import annotations
import json, os, subprocess, sys, time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TASK_FILE = ROOT / "automation" / "tasks.json"
REPORT_DIR = ROOT / "automation-report"
REPORT_DIR.mkdir(exist_ok=True)

ALLOWED = {
    "проверка_pwa": [sys.executable, "tests/check_pwa.py"],
    "проверка_страницы": [sys.executable, "tests/check_catalog_landing.py"],
    "проверка_модели": ["node", "tests/test_data_model.js"],
    "проверка_модели_продаж": ["node", "tests/test_sales_model.js"],
    "проверка_панели_продаж": [sys.executable, "tests/check_sales_workspace.py"],
    "проверка_обращений": [sys.executable, "tests/check_outreach_page.py"],
    "проверка_оператора": [sys.executable, "tests/test_telegram_operator.py"],
    "проверка_интеграций": [sys.executable, "tests/test_automation_integrations.py"],
    "проверка_ai_оператора": [sys.executable, "tests/test_ai_operator.py"],
    "проверка_ai_конвейера": [sys.executable, "tests/test_catalog_ai_pipeline.py"],
    "проверка_сервиса": [sys.executable, "-c",
        "from pathlib import Path; p=Path('catalog-profi/index.html'); "
        "s=p.read_text(encoding='utf-8'); "
        "assert 'КаталогПрофи' in s and 't.me/Vovan_vladimir77' in s; "
        "print('Страница услуги содержит название и контакт')"],
    "проверка_регламента": [sys.executable, "-c",
        "from pathlib import Path; "
        "p=Path('docs/ПРОЦЕСС_ВЫПОЛНЕНИЯ_ЗАКАЗА_КАТАЛОГПРОФИ.md'); "
        "s=p.read_text(encoding='utf-8'); "
        "required=['провер', 'результат', 'клиент']; "
        "missing=[x for x in required if x not in s.lower()]; "
        "assert not missing, f'Не найдены разделы: {missing}'; "
        "print('Регламент найден и содержит основные этапы')"],
}

def main() -> int:
    if not TASK_FILE.exists():
        print(f"Не найден файл очереди: {TASK_FILE}", file=sys.stderr)
        return 2
    config = json.loads(TASK_FILE.read_text(encoding="utf-8"))
    results, started = [], time.monotonic()
    for task in config.get("tasks", []):
        task_id, action = str(task.get("id", "без-id")), task.get("action")
        if task.get("enabled", True) is not True:
            results.append((task_id, "ПРОПУЩЕНО", "Задача отключена"))
            continue
        command = ALLOWED.get(action)
        if command is None:
            results.append((task_id, "ЗАПРЕЩЕНО", "Действие отсутствует в списке разрешённых"))
            continue
        try:
            run = subprocess.run(command, cwd=ROOT, text=True, capture_output=True,
                timeout=int(task.get("timeout_seconds", 120)),
                env={**os.environ, "PYTHONUTF8": "1"})
            output = (run.stdout + "\n" + run.stderr).strip()
            results.append((task_id, "УСПЕХ" if run.returncode == 0 else "ОШИБКА", output[-5000:]))
        except subprocess.TimeoutExpired:
            results.append((task_id, "ТАЙМ-АУТ", "Превышено допустимое время выполнения"))
        except Exception as exc:
            results.append((task_id, "ОШИБКА", f"{type(exc).__name__}: {exc}"))
    passed = sum(s == "УСПЕХ" for _, s, _ in results)
    failed = sum(s not in ("УСПЕХ", "ПРОПУЩЕНО") for _, s, _ in results)
    duration = round(time.monotonic() - started, 2)
    lines = ["# Отчёт облачного исполнителя AI Venture Factory", "",
        f"- Время UTC: {datetime.now(timezone.utc).isoformat()}",
        f"- Задач: {len(results)}; успешно: {passed}; ошибок/запретов: {failed}",
        f"- Длительность: {duration} сек.", "", "## Результаты"]
    for task_id, status, output in results:
        lines.extend([f"### {task_id}: {status}", "", output or "(нет вывода)", ""])
    lines.extend(["## Границы автоматизации", "",
        "Исполнитель выполняет только проверки из встроенного списка разрешённых действий. "
        "Он не изменяет продуктовый код, не публикует релизы, не связывается с клиентами, "
        "не получает доступ к банковским данным и не выполняет платежи.", ""])
    report = REPORT_DIR / "отчёт.md"
    report.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    return 1 if failed else 0

if __name__ == "__main__":
    raise SystemExit(main())
