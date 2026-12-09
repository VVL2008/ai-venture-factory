(function (root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.AIVFData = api;
})(globalThis, function () {
  'use strict';

  const STATUS = ['Новый', 'Связались', 'Переговоры', 'Клиент', 'Не подходит'];
  const MAX_ITEMS = 10000;

  function cleanText(value, limit = 2000) {
    return typeof value === 'string' ? value.trim().slice(0, limit) : '';
  }

  function normalizeDatabase(data) {
    if (!data || typeof data !== 'object' || Array.isArray(data)) {
      throw new Error('Неверная структура файла.');
    }
    for (const key of ['clients', 'tasks', 'leads']) {
      if (!Array.isArray(data[key]) || data[key].length > MAX_ITEMS) {
        throw new Error('В файле отсутствует список «' + key + '» или он слишком большой.');
      }
    }

    const ids = new Set();
    const uniqueId = item => {
      const id = (typeof item.id === 'string' || typeof item.id === 'number') ? String(item.id) : '';
      if (!id || ids.has(id)) throw new Error('Найдены пустые или повторяющиеся идентификаторы записей.');
      ids.add(id);
      return id;
    };

    const clients = data.clients.map(item => {
      if (!item || typeof item !== 'object' || Array.isArray(item)) throw new Error('Некорректная запись клиента.');
      const status = STATUS.includes(item.status) ? item.status : 'Новый';
      const name = cleanText(item.name, 250);
      if (!name) throw new Error('У клиента не указано название.');
      return { id: uniqueId(item), name, contact: cleanText(item.contact, 500), status };
    });

    const tasks = data.tasks.map(item => {
      if (!item || typeof item !== 'object' || Array.isArray(item)) throw new Error('Некорректная запись задачи.');
      const title = cleanText(item.title, 500);
      if (!title) throw new Error('У задачи не указано название.');
      const date = typeof item.date === 'string' && /^\\d{4}-\\d{2}-\\d{2}$/.test(item.date) ? item.date : '';
      return { id: uniqueId(item), title, date, done: item.done === true };
    });

    const leads = data.leads.map(item => {
      if (!item || typeof item !== 'object' || Array.isArray(item)) throw new Error('Некорректная запись критерия поиска.');
      const niche = cleanText(item.niche, 250);
      if (!niche) throw new Error('У критерия поиска не указана ниша.');
      return { id: uniqueId(item), niche, place: cleanText(item.place, 250), need: cleanText(item.need, 500) };
    });

    return { clients, tasks, leads };
  }

  return { STATUS, normalizeDatabase };
});
