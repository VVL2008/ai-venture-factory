#!/usr/bin/env python3
"""Структурная проверка локальной панели продаж КаталогПрофи."""
from html.parser import HTMLParser
from pathlib import Path
import re, subprocess, tempfile
ROOT=Path(__file__).resolve().parents[1]
PAGE=ROOT/"sales"/"index.html"
class Parser(HTMLParser):
    def __init__(self):
        super().__init__(); self.ids=[]; self.scripts=[]; self.in_script=False; self.buf=[]
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if "id" in a:self.ids.append(a["id"])
        if tag=="script" and "src" not in a:self.in_script=True;self.buf=[]
    def handle_data(self,data):
        if self.in_script:self.buf.append(data)
    def handle_endtag(self,tag):
        if tag=="script" and self.in_script:self.scripts.append("".join(self.buf));self.in_script=False
p=Parser()
if not PAGE.is_file():raise SystemExit("ОШИБКА: sales/index.html не найден")
html=PAGE.read_text(encoding="utf-8");p.feed(html)
errors=[]
duplicates=sorted({x for x in p.ids if p.ids.count(x)>1})
if duplicates:errors.append("Повторяющиеся id: "+", ".join(duplicates))
for item in ["Лиды и сделки","Подготовка коммерческого предложения","Резервная копия","localStorage","не подключено к банку"]:
    if item.lower() not in html.lower():errors.append("Не найден обязательный раздел: "+item)
for ident in ["leadForm","leadList","proposalLead","makeDraft","copyDraft","exportJson","exportCsv","importFile","kPaid","kPipeline"]:
    if ident not in p.ids:errors.append("Не найден элемент интерфейса: "+ident)
for n,script in enumerate(p.scripts,1):
    with tempfile.NamedTemporaryFile("w",suffix=".js",encoding="utf-8") as f:
        f.write(script);f.flush()
        r=subprocess.run(["node","--check",f.name],capture_output=True,text=True)
        if r.returncode:errors.append(f"Ошибка синтаксиса JS блока {n}: {r.stderr.strip()}")
if errors:
    print("ПРОВЕРКА НЕ ПРОЙДЕНА:")
    for e in errors:print(" - "+e)
    raise SystemExit(1)
print("ПРОВЕРКА ПРОЙДЕНА: панель продаж, формы, экспорт и черновик предложения структурно корректны.")
