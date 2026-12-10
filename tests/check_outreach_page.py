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
print("Контроль рекламных согласий: неподтверждённая отправка закрыта, контакты удалены — OK")
