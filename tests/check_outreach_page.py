from pathlib import Path
import re, subprocess, tempfile

page = Path("sales/outreach.html").read_text(encoding="utf-8")
required = ["Владкосметик", "ЦеМоС-Трейд", "ЭЛАСГО", "ЮРВЕС", "Компания Агора",
            "Копировать обращение", "Отправлено вручную", "Следующий шаг"]
missing = [x for x in required if x not in page]
assert not missing, f"Не найдены обязательные элементы: {missing}"
assert "mailto:" in page and "localStorage" in page
assert "form.submit" not in page and "fetch(" not in page
scripts = re.findall(r"<script>(.*?)</script>", page, re.S)
assert scripts, "JavaScript страницы не найден"
with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as f:
    f.write(scripts[-1])
    name = f.name
run = subprocess.run(["node", "--check", name], capture_output=True, text=True)
Path(name).unlink(missing_ok=True)
assert run.returncode == 0, run.stderr
print("Страница обращений: 5 компаний, локальный контроль статусов, JS синтаксис — OK")
