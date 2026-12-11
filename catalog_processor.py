from pathlib import Path
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from difflib import SequenceMatcher
from statistics import median
import re
import sys
import unicodedata


def norm(value):
    if value is None:
        return ""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(value))).strip()


def key(value):
    return "".join(c for c in norm(value).lower() if c.isalnum())


ALIASES = {
    "name": ["название", "наименование", "товар", "продукт", "name", "product"],
    "sku": ["артикул", "sku", "код товара", "код"],
    "brand": ["бренд", "производитель", "brand"],
    "price": ["цена", "стоимость", "price"],
    "quantity": ["количество", "остаток", "склад", "quantity", "stock"],
}


def find_column(headers, field):
    variants = [key(x) for x in ALIASES[field]]
    for i, header in enumerate(headers):
        if key(header) in variants:
            return i
    return None


def number(value):
    if value is None or str(value).strip() == "":
        return None
    if isinstance(value, (int, float)):
        return float(value)

    text = re.sub(r"[^\d,.\-]", "", str(value).replace(" ", ""))
    if "," in text and "." in text:
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    else:
        text = text.replace(",", ".")

    try:
        return float(text)
    except ValueError:
        return None




def critical_signature(value):
    text = norm(value).casefold()
    numbers = tuple(sorted(
        format(float(x.replace(",", ".")), "g")
        for x in re.findall(r"\d+(?:[.,]\d+)?", text)
    ))
    words = set("".join(c if c.isalnum() else " " for c in text).split())
    variants = {"pro", "max", "mini", "plus", "ultra", "lite",
                "макс", "мини", "плюс", "ультра", "лайт"}
    return numbers, tuple(sorted(words & variants))


def similarity(a, b):
    text_a = norm(a).casefold()
    text_b = norm(b).casefold()
    compact_a = key(text_a)
    compact_b = key(text_b)

    if not compact_a or not compact_b:
        return 0
    if critical_signature(text_a) != critical_signature(text_b):
        return 0

    direct = SequenceMatcher(None, compact_a, compact_b).ratio()
    words_a = sorted("".join(c if c.isalnum() else " " for c in text_a).split())
    words_b = sorted("".join(c if c.isalnum() else " " for c in text_b).split())
    word_score = SequenceMatcher(None, " ".join(words_a), " ".join(words_b)).ratio()
    return max(direct, word_score)


def process(source, destination):
    source = Path(source).expanduser().resolve()
    destination = Path(destination).expanduser().resolve()

    if source == destination:
        raise ValueError("Исходный файл и отчёт должны иметь разные пути.")
    if not source.is_file():
        raise FileNotFoundError(f"Исходный файл не найден: {source}")

    wb = load_workbook(source, data_only=True)
    ws = wb.active
    headers = [norm(c.value) for c in ws[1]]

    columns = {field: find_column(headers, field) for field in ALIASES}
    if columns["name"] is None:
        wb.close()
        raise ValueError("Не найден столбец «Название» или «Наименование».")
    if columns["price"] is None:
        wb.close()
        raise ValueError("Не найден обязательный столбец «Цена» или «Стоимость».")

    result = Workbook()
    clean = result.active
    clean.title = "Каталог"
    duplicates = result.create_sheet("Дубликаты")
    errors = result.create_sheet("Ошибки")
    similar = result.create_sheet("Похожие товары")

    clean.append(headers + ["Проверка", "Ключ сопоставления"])
    duplicates.append(["Строка исходника", "Артикул", "Название", "Причина"])
    errors.append(["Строка исходника", "Название", "Проблема"])
    similar.append([
        "Строка 1", "Артикул 1", "Название 1",
        "Строка 2", "Артикул 2", "Название 2",
        "Сходство", "Рекомендация"
    ])

    seen = {}
    records = []
    price_groups = {}
    duplicate_count = 0
    error_count = 0

    for row_number, values in enumerate(
        ws.iter_rows(min_row=2, values_only=True), start=2
    ):
        values = list(values[:len(headers)])
        if not any(v is not None and str(v).strip() for v in values):
            continue

        name = norm(values[columns["name"]])
        sku = norm(values[columns["sku"]]) if columns["sku"] is not None else ""
        brand = norm(values[columns["brand"]]) if columns["brand"] is not None else ""
        price = number(values[columns["price"]]) if columns["price"] is not None else None

        problems = []
        if not name:
            problems.append("Нет названия товара")

        if columns["price"] is not None:
            if price is None:
                problems.append("Цена отсутствует или не распознана")
            elif price < 0:
                problems.append("Отрицательная цена")
            elif price == 0:
                problems.append("Нулевая цена — проверьте")

        match_key = (
            "sku:" + key(brand) + ":" + key(sku)
            if sku else "name:" + key(brand) + ":" + key(name)
        )

        reason = ""
        if match_key in seen:
            previous = seen[match_key]
            if sku and key(previous["name"]) != key(name):
                reason = "Конфликт артикула"
            else:
                reason = "Повтор артикула" if sku else "Совпадение названия и бренда"
            duplicate_count += 1
            duplicates.append([row_number, sku, name, reason])
        else:
            seen[match_key] = {"row": row_number, "name": name}

        if problems:
            error_count += 1
            errors.append([row_number, name, "; ".join(problems)])

        clean.append(values + [
            "Дубликат" if reason else ("Проверить" if problems else "ОК"),
            match_key
        ])

        records.append({
            "row": row_number,
            "name": name,
            "sku": sku,
            "brand": brand,
            "price": price,
            "match_key": match_key
        })

        if price is not None and price > 0 and name:
            group = key(brand) + "|" + key(name)
            price_groups.setdefault(group, []).append((row_number, name, price))

    # Поиск необычных цен среди одинаковых товаров.
    for group in price_groups.values():
        if len(group) < 3:
            continue
        typical = median(item[2] for item in group)
        if typical <= 0:
            continue
        for row_number, name, price in group:
            if price > typical * 3 or price < typical / 3:
                errors.append([
                    row_number, name,
                    "Цена сильно отличается от типичной цены похожих записей"
                ])
                error_count += 1

    # Поиск похожих названий. Это подсказки, а не автоматическое объединение.
    if len(records) > 1500:
        raise ValueError(
            "В файле более 1500 товаров. Для этой версии нужен файл поменьше."
        )

    groups = {}
    for item in records:
        brand_key = key(item["brand"])
        if brand_key:
            groups.setdefault("brand:" + brand_key, []).append(item)

        words = set(
            "".join(
                ch if ch.isalnum() else " "
                for ch in norm(item["name"]).casefold()
            ).split()
        )
        for word in words:
            if len(word) >= 4:
                groups.setdefault("word:" + word[:4], []).append(item)

    checked_pairs = set()
    for group in groups.values():
        for i, first in enumerate(group):
            for second in group[i + 1:]:
                pair = tuple(sorted((first["row"], second["row"])))
                if pair in checked_pairs:
                    continue
                checked_pairs.add(pair)

                if first["match_key"] == second["match_key"]:
                    continue

                first_brand = key(first["brand"])
                second_brand = key(second["brand"])
                if first_brand and second_brand and first_brand != second_brand:
                    continue

                score = similarity(first["name"], second["name"])
                if score >= 0.82:
                    similar.append([
                        first["row"], first["sku"], first["name"],
                        second["row"], second["sku"], second["name"],
                        round(score * 100), "Проверьте: возможно, один товар"
                    ])

    for sheet in result.worksheets:
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="24476B")
        for column in sheet.columns:
            letter = get_column_letter(column[0].column)
            width = min(max(len(str(c.value or "")) for c in column) + 2, 42)
            sheet.column_dimensions[letter].width = max(width, 12)

    result.save(destination)
    wb.close()

    print("ОБРАБОТКА ЗАВЕРШЕНА")
    print("Товаров:", len(records))
    print("Дубликатов:", duplicate_count)
    print("Строк и записей с проблемами:", error_count)
    print("Похожих пар для проверки:", similar.max_row - 1)
    print("Результат:", destination)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("Использование: python catalog_processor.py вход.xlsx выход.xlsx")
        sys.exit(1)
    process(Path(sys.argv[1]), Path(sys.argv[2]))
