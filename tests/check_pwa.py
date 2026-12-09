#!/usr/bin/env python3
"""Проверка базовой целостности PWA без сторонних зависимостей."""
from html.parser import HTMLParser
from pathlib import Path
import json
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
errors = []


class PageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []
        self.tabs = []
        self.inline_scripts = []
        self.external_scripts = []
        self._script = False
        self._script_src = False
        self._buffer = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.ids.append(attrs["id"])
        if tag == "button" and attrs.get("data-tab"):
            self.tabs.append(attrs["data-tab"])
        if tag == "script":
            self._script = True
            self._script_src = "src" in attrs
            if self._script_src:
                self.external_scripts.append(attrs["src"])
            self._buffer = []

    def handle_data(self, data):
        if self._script and not self._script_src:
            self._buffer.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self._script:
            if not self._script_src:
                self.inline_scripts.append("".join(self._buffer))
            self._script = False
            self._script_src = False
            self._buffer = []


def check(condition, message):
    if not condition:
        errors.append(message)


page_path = ROOT / "index.html"
manifest_path = ROOT / "manifest.webmanifest"
worker_path = ROOT / "sw.js"

for path in (page_path, manifest_path, worker_path):
    check(path.is_file(), f"Отсутствует обязательный файл: {path.name}")

if page_path.is_file():
    page = page_path.read_text(encoding="utf-8")
    parser = PageParser()
    parser.feed(page)
    duplicates = sorted({item for item in parser.ids if parser.ids.count(item) > 1})
    check(not duplicates, "Повторяющиеся HTML id: " + ", ".join(duplicates))
    id_set = set(parser.ids)
    missing_tabs = sorted(set(parser.tabs) - id_set)
    check(not missing_tabs, "Для вкладок нет секций: " + ", ".join(missing_tabs))

    referenced_ids = set(re.findall(r"\$\(['\"]([A-Za-z][A-Za-z0-9_-]*)['\"]\)", page))
    missing_ids = sorted(referenced_ids - id_set)
    check(not missing_ids, "В JavaScript используются отсутствующие id: " + ", ".join(missing_ids))

    for required in ("const $ =", "const esc =", "function makeId", "const { STATUS, normalizeDatabase } = AIVFData"):
        check(required in page, f"В приложении отсутствует обязательная функция или модуль: {required}")

    for source in parser.external_scripts:
        source_path = (ROOT / source.removeprefix("./")).resolve()
        check(source_path.is_relative_to(ROOT) and source_path.is_file(),
              f"Не найден внешний JavaScript-файл: {source}")

    required_ids = {
        "clientForm", "taskForm", "leadForm", "exportBtn",
        "restoreBtn", "importFile", "clearBtn", "installBtn",
        "mClients", "mLeads", "mTasks", "mDone",
        "clientsList", "tasksList", "leadRequests", "recent"
    }
    missing_controls = sorted(required_ids - id_set)
    check(not missing_controls, "Отсутствуют обязательные элементы интерфейса: " + ", ".join(missing_controls))

    node = subprocess.run(["node", "--version"], capture_output=True, text=True)
    if node.returncode == 0:
        for number, script in enumerate(parser.inline_scripts, start=1):
            with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8") as temp:
                temp.write(script)
                temp.flush()
                result = subprocess.run(["node", "--check", temp.name], capture_output=True, text=True)
                check(result.returncode == 0, f"Ошибка синтаксиса JavaScript, встроенный блок {number}: {result.stderr.strip()}")
        for source in parser.external_scripts:
            source_path = (ROOT / source.removeprefix("./")).resolve()
            if source_path.is_file() and source_path.suffix == ".js":
                result = subprocess.run(["node", "--check", str(source_path)], capture_output=True, text=True)
                check(result.returncode == 0, f"Ошибка синтаксиса JavaScript, файл {source}: {result.stderr.strip()}")
        service_worker = ROOT / "sw.js"
        result = subprocess.run(["node", "--check", str(service_worker)], capture_output=True, text=True)
        check(result.returncode == 0, f"Ошибка синтаксиса service worker: {result.stderr.strip()}")
    else:
        print("ПРЕДУПРЕЖДЕНИЕ: Node.js не найден, синтаксис JavaScript пропущен.")

if manifest_path.is_file():
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        check(bool(manifest.get("name")), "В манифесте отсутствует name.")
        for icon in manifest.get("icons", []):
            icon_path = ROOT / icon.get("src", "")
            check(icon_path.is_file(), f"Не найден значок из манифеста: {icon.get('src')}")
    except (json.JSONDecodeError, OSError) as exc:
        errors.append(f"Некорректный манифест: {exc}")

if worker_path.is_file():
    worker = worker_path.read_text(encoding="utf-8")
    for required in ("self.skipWaiting()", "self.clients.claim()", "request.mode === 'navigate'", "url.origin !== self.location.origin"):
        check(required in worker, f"В service worker отсутствует обязательная защита: {required}")
    assets_match = re.search(r"const\s+ASSETS\s*=\s*\[(.*?)\]", worker, re.S)
    if assets_match:
        assets = re.findall(r"['\"]([^'\"]+)['\"]", assets_match.group(1))
        for asset in assets:
            if asset.startswith("./"):
                check((ROOT / asset[2:]).exists(), f"Service worker ссылается на отсутствующий путь: {asset}")
    else:
        errors.append("Не удалось найти список ASSETS в service worker.")

if errors:
    print("ПРОВЕРКА НЕ ПРОЙДЕНА:")
    for error in errors:
        print(" - " + error)
    raise SystemExit(1)

print("ПРОВЕРКА ПРОЙДЕНА: базовая структура PWA целостна.")
