from openpyxl import Workbook, load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from zipfile import BadZipFile

import pytest

from catalog_processor import process, number


def make_catalog(path, headers, rows):
    wb = Workbook()
    ws = wb.active
    ws.append(headers)

    for row in rows:
        ws.append(row)

    wb.save(path)


def read_sheet(path, sheet_name):
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        return list(wb[sheet_name].iter_rows(values_only=True))
    finally:
        wb.close()


def test_negative_and_zero_prices_are_reported(tmp_path):
    source = tmp_path / "input.xlsx"
    output = tmp_path / "output.xlsx"

    make_catalog(
        source,
        ["Артикул", "Название", "Цена"],
        [
            ["A1", "Отрицательная цена", -100],
            ["A2", "Нулевая цена", 0],
            ["A3", "Обычная цена", 100],
        ],
    )

    process(source, output)
    errors = read_sheet(output, "Ошибки")

    assert any("Отрицательная цена" in str(row) for row in errors)
    assert any("Нулевая цена" in str(row) for row in errors)


def test_price_parser_handles_russian_formats():
    assert number("1 234,50 ₽") == 1234.5
    assert number("1.234,50") == 1234.5
    assert number("2500.75") == 2500.75
    assert number("не указано") is None
    assert number(None) is None


def test_empty_product_name_is_reported(tmp_path):
    source = tmp_path / "input.xlsx"
    output = tmp_path / "output.xlsx"

    make_catalog(
        source,
        ["Артикул", "Название", "Цена"],
        [["A1", None, 100]],
    )

    process(source, output)
    errors = read_sheet(output, "Ошибки")

    assert any("Нет названия товара" in str(row) for row in errors)


def test_duplicate_without_sku_is_detected(tmp_path):
    source = tmp_path / "input.xlsx"
    output = tmp_path / "output.xlsx"

    make_catalog(
        source,
        ["Название", "Бренд", "Цена"],
        [
            ["Кабель USB-C", "Baseus", 100],
            ["Кабель USB-C", "Baseus", 100],
        ],
    )

    process(source, output)
    duplicates = read_sheet(output, "Дубликаты")

    assert len(duplicates) == 2
    assert "Совпадение названия и бренда" in str(duplicates[1])


def test_missing_name_column_is_rejected(tmp_path):
    source = tmp_path / "input.xlsx"
    output = tmp_path / "output.xlsx"

    make_catalog(
        source,
        ["Артикул", "Цена"],
        [["A1", 100]],
    )

    with pytest.raises(ValueError, match="Не найден столбец"):
        process(source, output)


def test_invalid_excel_file_is_rejected(tmp_path):
    source = tmp_path / "broken.xlsx"
    output = tmp_path / "output.xlsx"

    source.write_text("Это не Excel-файл", encoding="utf-8")

    with pytest.raises((InvalidFileException, BadZipFile)):
        process(source, output)


def test_missing_price_column_is_rejected(tmp_path):
    source = tmp_path / "input.xlsx"
    output = tmp_path / "output.xlsx"
    make_catalog(source, ["Артикул", "Название"], [["A1", "Телефон"]])

    with pytest.raises(ValueError, match="Цена"):
        process(source, output)

    assert not output.exists()


def test_same_input_and_output_path_is_rejected(tmp_path):
    source = tmp_path / "input.xlsx"
    make_catalog(source, ["Артикул", "Название", "Цена"], [["A1", "Телефон", 100]])
    original = source.read_bytes()

    with pytest.raises(ValueError, match="разные пути"):
        process(source, source)

    assert source.read_bytes() == original


def test_same_sku_with_different_names_is_reported_as_conflict(tmp_path):
    source = tmp_path / "input.xlsx"
    output = tmp_path / "output.xlsx"

    make_catalog(
        source,
        ["Артикул", "Название", "Бренд", "Цена"],
        [
            ["A1", "Samsung Galaxy A54", "Samsung", 20000],
            ["A1", "iPhone 15", "Samsung", 50000],
        ],
    )

    process(source, output)
    duplicates = read_sheet(output, "Дубликаты")

    assert len(duplicates) == 2
    assert "Конфликт артикула" in str(duplicates[1])


def test_same_sku_from_different_brands_is_not_duplicate(tmp_path):
    source = tmp_path / "input.xlsx"
    output = tmp_path / "output.xlsx"

    make_catalog(
        source,
        ["Артикул", "Название", "Бренд", "Цена"],
        [
            ["A1", "Телефон", "Samsung", 20000],
            ["A1", "Телефон", "Xiaomi", 15000],
        ],
    )

    process(source, output)
    duplicates = read_sheet(output, "Дубликаты")

    assert len(duplicates) == 1


def test_similar_names_from_different_brands_are_not_matched(tmp_path):
    source = tmp_path / "input.xlsx"
    output = tmp_path / "output.xlsx"

    make_catalog(
        source,
        ["Артикул", "Название", "Бренд", "Цена"],
        [
            ["A1", "Кабель USB-C 2 метра", "Baseus", 500],
            ["A2", "Кабель USB-C 2 метра", "Ugreen", 600],
        ],
    )

    process(source, output)
    similar = read_sheet(output, "Похожие товары")

    assert len(similar) == 1
