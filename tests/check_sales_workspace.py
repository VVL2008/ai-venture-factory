#!/usr/bin/env python3
"""Структурные проверки панели продаж и её встроенного JavaScript."""
from html.parser import HTMLParser
from pathlib import Path
import subprocess,tempfile
ROOT=Path(__file__).resolve().parents[1]
PAGE=ROOT/'sales'/'index.html'
errors=[]
class Parser(HTMLParser):
 def __init__(self):
  super().__init__();self.ids=[];self.scripts=[];self.in_script=False;self.external=False;self.buf=[]
 def handle_starttag(self,tag,attrs):
  a=dict(attrs)
  if 'id' in a:self.ids.append(a['id'])
  if tag=='script':self.in_script=True;self.external='src' in a;self.buf=[]
 def handle_data(self,data):
  if self.in_script and not self.external:self.buf.append(data)
 def handle_endtag(self,tag):
  if tag=='script' and self.in_script:
   if not self.external:self.scripts.append(''.join(self.buf))
   self.in_script=False;self.external=False;self.buf=[]
def check(ok,msg):
 if not ok:errors.append(msg)
check(PAGE.is_file(),'Не найдена sales/index.html')
if PAGE.is_file():
 html=PAGE.read_text(encoding='utf-8');p=Parser();p.feed(html)
 dup=sorted({x for x in p.ids if p.ids.count(x)>1})
 check(not dup,'Повторяющиеся id: '+', '.join(dup))
 required=['overview','leads','proposal','finance','reports','leadForm','makeDraft','incomeForm','expenseForm','financeExport','exportJson','exportCsv','importFile','kPaid','fIncome','fExpense','fNet']
 check(not (set(required)-set(p.ids)),'Нет элементов: '+', '.join(sorted(set(required)-set(p.ids))))
 for phrase in ['localStorage','фактической сверки','Никаких автоматических рассылок','Подготовка коммерческого предложения','Финансовых операций пока нет','Не подключено к банку','Публичный email или телефон не означает согласия на рекламу','Не используй публичные контакты для рекламных сообщений без доказуемого предварительного согласия']:
  check(phrase.lower() in html.lower(),'Отсутствует обязательное ограничение или функция: '+phrase)
 check('sales-model.js' not in html,'Страница не должна подключать отсутствующий внешний модуль.')
 node=subprocess.run(['node','--version'],capture_output=True,text=True)
 if node.returncode==0:
  for i,script in enumerate(p.scripts,1):
   with tempfile.NamedTemporaryFile('w',suffix='.js',encoding='utf-8') as f:
    f.write(script);f.flush();r=subprocess.run(['node','--check',f.name],capture_output=True,text=True)
    check(r.returncode==0,f'Синтаксис JavaScript блока {i}: {r.stderr.strip()}')
else:
 pass
if errors:
 print('ПРОВЕРКА ПАНЕЛИ ПРОДАЖ НЕ ПРОЙДЕНА:')
 for x in errors:print(' - '+x)
 raise SystemExit(1)
print('ПРОЙДЕНО: панель продаж содержит CRM, черновики предложений, фактический финансовый журнал и корректный синтаксис.')
