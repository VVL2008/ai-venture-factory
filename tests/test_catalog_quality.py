from catalog_processor import similarity

tests = [
    ("Телефон Samsung A54", "Samsung A54 телефон", True),
    ("Samsung A54 128 GB", "Samsung A54 128GB", True),
    ("Кабель USB-C 2 м", "Кабель 2 метра USB-C", True),
    ("Samsung 128 GB", "Samsung 256 GB", False),
    ("iPhone 15 Pro", "iPhone 15 Pro Max", False),
    ("Молоко 3.2%", "Молоко 1.5%", False),
    ("Кабель 1 метр", "Кабель 2 метра", False),
    ("Ноутбук Lenovo 16 GB", "Ноутбук Lenovo 32 GB", False),
]

failed = 0

print("ПРОВЕРКА КАЧЕСТВА СОПОСТАВЛЕНИЯ")
print("-" * 55)

for first, second, should_match in tests:
    score = similarity(first, second)
    passed = score >= 0.75 if should_match else score == 0
    if not passed:
        failed += 1
    result = "ПРОЙДЕНО" if passed else "ОШИБКА"
    print(f"{result}: {first} / {second} — {score:.0%}")

print("-" * 55)
print(f"Проверок: {len(tests)}")
print(f"Ошибок: {failed}")

if failed:
    print("НУЖНА ДОРАБОТКА")
else:
    print("ВСЕ ПРОВЕРКИ ПРОЙДЕНЫ")
