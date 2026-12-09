#!/usr/bin/env python3
"""Проверка публичной страницы КаталогПрофи."""
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "catalog-profi" / "index.html"
ERRORS = []


class LandingParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.tags = []
        self.text = []
        self.forms = 0

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        self.tags.append(tag)
        if tag == "a":
            self.links.append(values)
        if tag == "form":
            self.forms += 1

    def handle_data(self, data):
        self.text.append(data)


def check(condition, message):
    if not condition:
        ERRORS.append(message)


if not PAGE.is_file():
    raise SystemExit("ОШИБКА: не найдена страница catalog-profi/index.html")

html = PAGE.read_text(encoding="utf-8")
parser = LandingParser()
parser.feed(html)
plain = " ".join(parser.text)

for required in (
    "КаталогПрофи",
    "Дубли товаров",
    "Ошибки цен",
    "Похожие товары",
    "тестируемый прототип",
    "не объединяются автоматически",
    "не отправляйте конфиденциальные файлы",
):
    check(required.lower() in plain.lower(), "На странице отсутствует обязательный текст: " + required)

telegram = [link for link in parser.links if link.get("href") == "https://t.me/Vovan_vladimir77"]
check(bool(telegram), "Не найдена подтверждённая ссылка Telegram для связи.")
for link in telegram:
    check(link.get("target") == "_blank", "Внешняя ссылка должна открываться в новой вкладке.")
    rel = set(link.get("rel", "").split())
    check({"noopener", "noreferrer"}.issubset(rel), "Внешняя ссылка должна иметь noopener и noreferrer.")

check(parser.forms == 0, "Публичная страница не должна собирать файлы или персональные данные через неподготовленную форму.")
check("<meta name=\"description\"" in html, "Отсутствует SEO description.")
check("<html lang=\"ru\">" in html, "Не указан русский язык страницы.")

if ERRORS:
    print("ПРОВЕРКА СТРАНИЦЫ НЕ ПРОЙДЕНА:")
    for error in ERRORS:
        print(" - " + error)
    raise SystemExit(1)

print("ПРОВЕРКА ПРОЙДЕНА: публичная страница содержит описание услуги, ограничения и безопасную ссылку связи.")
