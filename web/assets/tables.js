// Table overview: the tables of each dataset with row counts, dates and columns.

import {
  el, formatBytes, formatNumber, loadStatus, renderChrome, renderLoadError, sqlLink, statusBadge,
} from './common.js';

function previewQuery(dataset, table) {
  return `SELECT *\nFROM ${dataset.id}.${table.table}\nLIMIT 100`;
}

function renderColumns(table) {
  return el('ul', { class: 'column-list' }, table.columns.map((c) => el('li', {},
    el('span', { class: 'col-name' }, c.name),
    el('span', { class: 'col-type', title: c.type }, c.type))));
}

function renderRows(dataset, table) {
  const id = `cols-${dataset.id}-${table.table}`;
  const toggle = el('button', { class: 'toggle', 'aria-expanded': 'false', 'aria-controls': id },
    el('span', { class: 'mono' }, table.table));
  const notes = [];
  if (table.mode === 'full') notes.push(el('span', { class: 'tag', title: 'All records of the table, not only the window' }, 'full'));
  if (table.raw_json) notes.push(el('span', { class: 'tag', title: 'Columns could not be inferred; records are in the column json' }, 'raw JSON'));
  if (table.rows === 0) notes.push(el('span', { class: 'tag', title: 'No file of this table falls into the window' }, 'no records in window'));

  const main = el('tr', { 'data-search': [table.table, ...table.columns.map((c) => c.name)].join(' ').toLowerCase() },
    el('td', {}, toggle, notes.length ? ' ' : '', ...notes.flatMap((n) => [n, ' '])),
    el('td', { class: 'num' }, formatNumber(table.rows)),
    el('td', { class: 'num' }, formatNumber(table.columns.length)),
    el('td', {}, table.first_day ? `${table.first_day} to ${table.last_day}` : el('span', { class: 'muted' }, 'none')),
    el('td', {}, table.newest_day),
    el('td', { class: 'num' }, `${formatNumber(table.files)} of ${formatNumber(table.files_in_repository)}`),
    el('td', { class: 'num' }, formatBytes(table.size_bytes)),
    el('td', { class: 'row-links' }, el('a', { href: sqlLink(previewQuery(dataset, table)) }, 'Query'),
      el('a', { href: table.path, download: `${dataset.id}.${table.table}.parquet` }, 'Parquet')));
  const detail = el('tr', { class: 'columns-row', id, hidden: true },
    el('td', { colspan: 8 }, renderColumns(table)));
  toggle.addEventListener('click', () => {
    const open = toggle.getAttribute('aria-expanded') === 'true';
    toggle.setAttribute('aria-expanded', String(!open));
    detail.hidden = open;
  });
  return [main, detail];
}

function renderDataset(dataset) {
  const head = el('tr', {},
    el('th', { scope: 'col' }, 'Table'),
    el('th', { scope: 'col', class: 'num' }, 'Records'),
    el('th', { scope: 'col', class: 'num' }, 'Columns'),
    el('th', { scope: 'col' }, 'Dates loaded'),
    el('th', { scope: 'col' }, 'Newest file'),
    el('th', { scope: 'col', class: 'num' }, 'Files loaded'),
    el('th', { scope: 'col', class: 'num' }, 'Size'),
    el('th', { scope: 'col' }, el('span', { class: 'visually-hidden' }, 'Links')));
  const body = el('tbody', {}, dataset.tables.flatMap((t) => renderRows(dataset, t)));
  return el('section', { class: 'dataset-section', id: dataset.id },
    el('header', {},
      el('h2', {}, dataset.title),
      el('span', { class: 'mono small muted' }, `schema ${dataset.id}`),
      statusBadge(dataset.status),
      el('a', { class: 'small', href: dataset.url }, 'Repository')),
    el('div', { class: 'panel scroll' },
      el('table', { class: 'data' }, el('thead', {}, head), body)));
}

function applyFilter(text) {
  const query = text.trim().toLowerCase();
  let visible = 0;
  let total = 0;
  for (const section of document.querySelectorAll('.dataset-section')) {
    let sectionVisible = 0;
    for (const row of section.querySelectorAll('tr[data-search]')) {
      total += 1;
      const match = !query || row.dataset.search.includes(query);
      row.hidden = !match;
      const detail = row.nextElementSibling;
      if (!match && detail) detail.hidden = true;
      if (match && detail) {
        const toggle = row.querySelector('.toggle');
        detail.hidden = toggle.getAttribute('aria-expanded') !== 'true';
      }
      if (match) sectionVisible += 1;
    }
    section.hidden = sectionVisible === 0;
    visible += sectionVisible;
  }
  document.getElementById('filter-count').textContent = query ? `${visible} of ${total} tables` : `${total} tables`;
}

async function main() {
  const content = document.getElementById('content');
  let status;
  try {
    status = await loadStatus();
  } catch (error) {
    renderChrome();
    renderLoadError(content, error);
    return;
  }
  renderChrome(status);
  document.getElementById('lead').textContent = `Records of the last ${status.window_days} days `
    + `(files dated ${status.window_start} or later). Tables marked full hold all records. `
    + 'Every table has the column _file_date, the date of the file a record was read from.';
  content.replaceChildren(...status.datasets.map(renderDataset));

  const filter = document.getElementById('filter');
  filter.addEventListener('input', () => applyFilter(filter.value));
  applyFilter('');
  if (location.hash) document.getElementById(location.hash.slice(1))?.scrollIntoView();
}

main();
