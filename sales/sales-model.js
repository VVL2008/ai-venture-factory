(function(root,factory){const api=factory();if(typeof module!=="undefined"&&module.exports)module.exports=api;root.SalesModel=api;})(globalThis,function(){
'use strict';
const LEAD_STATUS=['Новый','Проверен','Контакт запланирован','Ответ получен','Переговоры','Пилот согласован','Клиент','Не подходит'];
const ORDER_STATUS=['Ожидает согласования','Согласован','В работе','На проверке','Передан клиенту','Закрыт','Отменён'];
const MAX=10000;
const text=(v,n=1000)=>typeof v==='string'?v.trim().slice(0,n):'';
const money=v=>{const n=Number(v);return Number.isFinite(n)&&n>=0?Math.round(n*100)/100:0;};
function normalize(data){
 if(!data||typeof data!=='object'||Array.isArray(data))throw Error('Неверная структура базы продаж.');
 for(const k of ['leads','proposals','orders','payments','expenses','activities'])if(!Array.isArray(data[k])||data[k].length>MAX)throw Error('Некорректный или слишком большой список: '+k);
 const ids=new Set(),id=x=>{const v=text(String(x.id??''),80);if(!v||ids.has(v))throw Error('Пустой или повторяющийся идентификатор.');ids.add(v);return v;};
 const leads=data.leads.map(x=>{if(!x||typeof x!=='object'||Array.isArray(x))throw Error('Некорректный лид.');const company=text(x.company,200);if(!company)throw Error('У лида не указана компания.');return{id:id(x),company,site:text(x.site,300),contact:text(x.contact,300),source:text(x.source,200),niche:text(x.niche,200),problem:text(x.problem,1000),status:LEAD_STATUS.includes(x.status)?x.status:'Новый',next:text(x.next,500),notes:text(x.notes,2000),created:text(x.created,40)};});
 const proposals=data.proposals.map(x=>{if(!x||typeof x!=='object'||Array.isArray(x))throw Error('Некорректное предложение.');const title=text(x.title,250);if(!title)throw Error('У предложения нет названия.');return{id:id(x),leadId:text(x.leadId,80),title,scope:text(x.scope,2000),price:money(x.price),deadline:text(x.deadline,100),status:text(x.status,50)||'Черновик',created:text(x.created,40)};});
 const orders=data.orders.map(x=>{if(!x||typeof x!=='object'||Array.isArray(x))throw Error('Некорректный заказ.');const title=text(x.title,250);if(!title)throw Error('У заказа нет названия.');return{id:id(x),leadId:text(x.leadId,80),title,amount:money(x.amount),status:ORDER_STATUS.includes(x.status)?x.status:'Согласован',due:text(x.due,40),notes:text(x.notes,2000),created:text(x.created,40)};});
 const entries=(key)=>data[key].map(x=>{if(!x||typeof x!=='object'||Array.isArray(x))throw Error('Некорректная финансовая запись.');const amount=money(x.amount);if(amount<=0)throw Error('Сумма финансовой записи должна быть больше нуля.');return{id:id(x),orderId:text(x.orderId,80),amount,date:text(x.date,40),description:text(x.description,500),method:text(x.method,100)};});
 const payments=entries('payments'),expenses=entries('expenses');
 const activities=data.activities.map(x=>{if(!x||typeof x!=='object'||Array.isArray(x))throw Error('Некорректная запись истории.');const body=text(x.body,2000);if(!body)throw Error('Пустая запись истории.');return{id:id(x),leadId:text(x.leadId,80),date:text(x.date,40),kind:text(x.kind,80),body};});
 return{leads,proposals,orders,payments,expenses,activities};
}
function metrics(db){const paid=db.payments.reduce((s,x)=>s+x.amount,0),spent=db.expenses.reduce((s,x)=>s+x.amount,0);return{leads:db.leads.length,proposals:db.proposals.length,orders:db.orders.filter(x=>!['Закрыт','Отменён'].includes(x.status)).length,paid,spent,net:paid-spent,unpaid:db.orders.reduce((s,o)=>s+Math.max(0,o.amount-db.payments.filter(p=>p.orderId===o.id).reduce((a,p)=>a+p.amount,0)),0)};}
return{LEAD_STATUS,ORDER_STATUS,normalize,metrics};
});