"""Приём только безопасно проверенных XLSX. Сетевой endpoint настраивается отдельно."""
from __future__ import annotations
import os
import uuid
import zipfile
from pathlib import Path, PurePosixPath
from feature_flags import FeatureFlags
from xml.etree import ElementTree

MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_EXPANDED_BYTES = 100 * 1024 * 1024
MAX_ZIP_ENTRIES = 2000
MAX_COMPRESSION_RATIO = 100

class InvalidWorkbook(ValueError):
    pass

def validate_xlsx(data: bytes) -> dict:
    if not isinstance(data, bytes) or not data:
        raise InvalidWorkbook("Файл пуст.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise InvalidWorkbook("Размер файла превышает 20 МБ.")
    try:
        import io
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            items = archive.infolist()
            if len(items) > MAX_ZIP_ENTRIES:
                raise InvalidWorkbook("Слишком много элементов внутри архива.")
            total = 0
            names = set()
            for item in items:
                name = item.filename
                path = PurePosixPath(name)
                if path.is_absolute() or ".." in path.parts or "\\" in name:
                    raise InvalidWorkbook("Недопустимый путь внутри XLSX.")
                if item.flag_bits & 0x1:
                    raise InvalidWorkbook("Зашифрованные XLSX не поддерживаются.")
                if name in names:
                    raise InvalidWorkbook("В архиве есть повторяющиеся пути.")
                names.add(name)
                total += item.file_size
                if total > MAX_EXPANDED_BYTES:
                    raise InvalidWorkbook("Распакованный файл слишком большой.")
                if item.file_size and item.compress_size == 0:
                    raise InvalidWorkbook("Подозрительная структура архива.")
                if item.compress_size and item.file_size / item.compress_size > MAX_COMPRESSION_RATIO:
                    raise InvalidWorkbook("Слишком высокая степень сжатия.")
                low = name.lower()
                if "vbaproject.bin" in low or low.startswith("xl/externallinks/") or low.startswith("xl/embeddings/"):
                    raise InvalidWorkbook("Макросы, внешние ссылки и встроенные объекты запрещены.")
            required = {"[Content_Types].xml", "xl/workbook.xml"}
            if not required.issubset(names):
                raise InvalidWorkbook("Это не полноценный файл Excel XLSX.")
            workbook = ElementTree.fromstring(archive.read("xl/workbook.xml"))
            sheets = [node for node in workbook.iter() if node.tag.endswith("}sheet")]
            if not sheets:
                raise InvalidWorkbook("В книге не найдено листов.")
            if len(sheets) > 100:
                raise InvalidWorkbook("Слишком много листов.")
            return {"bytes": len(data), "expanded_bytes": total, "sheets": len(sheets)}
    except InvalidWorkbook:
        raise
    except (zipfile.BadZipFile, ElementTree.ParseError, OSError, KeyError) as exc:
        raise InvalidWorkbook("Файл повреждён или имеет неверный формат.") from exc

def store_xlsx(data: bytes, storage_dir: str | Path, scanner=None) -> tuple[Path, dict]:
    """Сохраняет только после проверки XLSX и явного результата антивирусного сканера."""
    FeatureFlags.from_env().require("files")
    # Сначала структурная проверка: не передаём заведомо неверные данные
    # антивирусному адаптеру и не вызываем его без валидного XLSX.
    metadata = validate_xlsx(data)
    if scanner is None or scanner(data) is not True:
        raise InvalidWorkbook("Файл не сохранён: нет подтверждённого результата антивирусного сканирования.")
    root = Path(storage_dir).expanduser()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        root.chmod(0o700)
    except OSError:
        pass
    target = root / (uuid.uuid4().hex + ".xlsx")
    temporary = root / (target.name + ".part")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
        try:
            target.chmod(0o600)
        except OSError:
            pass
    finally:
        if temporary.exists():
            temporary.unlink()
    return target, metadata
