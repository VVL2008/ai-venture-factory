from pathlib import Path

page = Path("sales/outreach.html").read_text(encoding="utf-8")
required = [
    "Рекламная отправка закрыта",
    "не подтверждали интерес",
    "предварительное согласие",
    "Входящий запрос — не согласие на рассылку",
    "Не отправлять письма и сообщения",
    "https://vvl2008.github.io/ai-venture-factory/catalog-profi/",
]
missing = [item for item in required if item not in page]
assert not missing, f"Не найдены обязательные элементы: {missing}"
for forbidden in ["mailto:", "Копировать обращение", "Отправлено вручную", "zakaz@", "agora@"]:
    assert forbidden not in page, f"Небезопасный элемент остался: {forbidden}"

launch = Path("docs/ПЛАН_ЗАПУСКА_ЗАВТРА.md").read_text(encoding="utf-8")
for phrase in ["без холодной рассылки", "не принимать файл", "без доказуемого предварительного согласия не отправлять", "900 ₽", "ERID", "статья 18.1"]:
    assert phrase in launch, f"В плане запуска отсутствует: {phrase}"

replies = Path("docs/ШАБЛОНЫ_ОТВЕТОВ_НА_ВХОДЯЩИЕ_ЗАЯВКИ.md").read_text(encoding="utf-8")
assert "только в ответ на сообщение" in replies
assert "не являются доказательством согласия" in replies

segments = Path("docs/ИССЛЕДОВАНИЕ_СЕГМЕНТОВ_КАТАЛОГПРОФИ.md").read_text(encoding="utf-8")
assert "не список для рассылки" in segments
assert "не отправлять рекламные письма" in segments.lower()

landing = Path("catalog-profi/index.html").read_text(encoding="utf-8")
assert "самостоятельно отправить" in landing
assert "сайт не сохраняет введённые данные" in landing
print("Проверка безопасного запуска: холодная реклама закрыта, входящие сценарии и границы данных подтверждены — OK")
