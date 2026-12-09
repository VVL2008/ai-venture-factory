'use strict';
const assert=require('node:assert/strict');
const {normalize,metrics,LEAD_STATUS,ORDER_STATUS}=require('../sales/sales-model.js');
const db=normalize({
 leads:[{id:'l1',company:'Магазин',status:'Клиент',site:'https://example.test',contact:'',source:'Сайт',niche:'Товары',problem:'Дубли',next:'Связаться',notes:'',created:'2026-12-10'}],
 proposals:[{id:'p1',leadId:'l1',title:'Пилот',scope:'Проверка',price:2500,status:'Черновик',deadline:'3 дня',created:'2026-12-10'}],
 orders:[{id:'o1',leadId:'l1',title:'Обработка каталога',amount:2500,status:'В работе',due:'2026-12-15',notes:'',created:'2026-12-10'}],
 payments:[{id:'pay1',orderId:'o1',amount:1000,date:'2026-12-10',description:'Аванс',method:'Перевод'}],
 expenses:[{id:'e1',orderId:'o1',amount:200,date:'2026-12-10',description:'Хостинг',method:'Карта'}],
 activities:[{id:'a1',leadId:'l1',date:'2026-12-10',kind:'Контакт',body:'Обсудили тест'}]
});
assert.equal(db.leads[0].company,'Магазин');
assert.equal(metrics(db).paid,1000);
assert.equal(metrics(db).spent,200);
assert.equal(metrics(db).net,800);
assert.equal(metrics(db).unpaid,1500);
assert.equal(metrics(db).orders,1);
assert.equal(LEAD_STATUS.length,8);
assert.equal(ORDER_STATUS.length,7);
assert.deepEqual(normalize({leads:[],proposals:[],orders:[],payments:[],expenses:[],activities:[]}),{leads:[],proposals:[],orders:[],payments:[],expenses:[],activities:[]});
assert.throws(()=>normalize({leads:[{id:'x',company:'X'},{id:'x',company:'Y'}],proposals:[],orders:[],payments:[],expenses:[],activities:[]}));
assert.throws(()=>normalize({leads:[],proposals:[],orders:[],payments:[{id:'p',amount:0}],expenses:[],activities:[]}));
assert.throws(()=>normalize({leads:[],proposals:[{id:'p',title:''}],orders:[],payments:[],expenses:[],activities:[]}));
console.log('ПРОЙДЕНО: CRM, предложения, заказы, поступления, расходы и защита структуры.');
