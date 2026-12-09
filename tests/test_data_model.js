'use strict';
const assert = require('node:assert/strict');
const { STATUS, normalizeDatabase } = require('../data-model.js');

const legacy = {
  clients: [{ id: 1, name: ' Магазин ', contact: 'mail@example.test', status: 'Клиент', ignored: 'x' }],
  tasks: [{ id: 2, title: 'Проверить каталог', date: '2026-12-10', done: true }],
  leads: [{ id: 3, niche: 'Оптовая торговля', place: 'Казань', need: 'Обработка Excel' }]
};
const normalized = normalizeDatabase(legacy);
assert.equal(normalized.clients[0].name, 'Магазин');
assert.equal(normalized.clients[0].status, 'Клиент');
assert.equal(normalized.tasks[0].done, true);
assert.equal(normalized.tasks[0].date, '2026-12-10');
assert.equal(normalized.leads[0].place, 'Казань');
assert.equal(Object.hasOwn(normalized.clients[0], 'ignored'), false);


const invalidDate = normalizeDatabase({
  clients: [], tasks: [{ id: 't1', title: 'Проверка', date: 'вчера', done: false }], leads: []
});
assert.equal(invalidDate.tasks[0].date, '');
assert.equal(invalidDate.tasks[0].done, false);
assert.throws(() => normalizeDatabase({
  clients: [{ id: '', name: 'Пустой ID' }], tasks: [], leads: []
}), /идентификаторы/);

const unknownStatus = normalizeDatabase({
  clients: [{ id: 'c1', name: 'Компания', status: 'неизвестно' }],
  tasks: [], leads: []
});
assert.equal(unknownStatus.clients[0].status, 'Новый');

const longName = 'я'.repeat(500);
const limited = normalizeDatabase({
  clients: [{ id: 'c1', name: longName }],
  tasks: [], leads: []
});
assert.equal(limited.clients[0].name.length, 250);

assert.throws(() => normalizeDatabase(null), /структура/);
assert.throws(() => normalizeDatabase({ clients: [], tasks: [] }), /список/);
assert.throws(() => normalizeDatabase({
  clients: [{ id: 1, name: 'A' }, { id: 1, name: 'B' }],
  tasks: [], leads: []
}), /идентификаторы/);
assert.throws(() => normalizeDatabase({
  clients: [{ id: 1, name: '' }],
  tasks: [], leads: []
}), /название/);
assert.throws(() => normalizeDatabase({
  clients: [], tasks: [{ id: 1, title: 'Задача' }],
  leads: [{ id: 1, niche: 'Ниша' }]
}), /идентификаторы/);

const oversized = { clients: Array(10001).fill({ id: 1, name: 'X' }), tasks: [], leads: [] };
assert.throws(() => normalizeDatabase(oversized), /слишком большой/);
assert.equal(STATUS.length, 5);
console.log('ПРОЙДЕНО: проверки модели данных и восстановления.');
