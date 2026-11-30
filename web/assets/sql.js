// SQL console: DuckDB-WASM runs the queries in the browser on the Parquet files of the site.
// A table is downloaded and registered as the view <dataset>.<table> when a query first
// names it, so that the page does not download all tables up front.

import * as duckdb from 'https://cdn.jsdelivr.net/npm/@duckdb/duckdb-wasm@1.32.0/+esm';
import {
  el, formatBytes, formatNumber, loadStatus, renderChrome, renderLoadError,
} from './common.js';

const DISPLAY_LIMIT = 1000;

const editor = document.getElementById('sql');
const runButton = document.getElementById('run');
const downloadButton = document.getElementById('download');
const examplesSelect = document.getElementById('examples');
const statusLine = document.getElementById('query-status');
const results = document.getElementById('results');

let status = null;
let conn = null;
let db = null;
let running = false;
let lastResult = null;
const catalogTables = [];
const loads = new Map();

function setStatus(text, isError = false) {
  statusLine.textContent = text;
  statusLine.classList.toggle('error', isError);
}

function quoteIdent(name) {
  return `"${name.replace(/"/g, '""')}"`;
}

function escapeRegExp(text) {
  return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

async function initEngine() {
  const bundle = await duckdb.selectBundle(duckdb.getJsDelivrBundles());
  // A worker cannot be started from another origin directly; a local script imports it
  const workerUrl = URL.createObjectURL(
    new Blob([`importScripts("${bundle.mainWorker}");`], { type: 'text/javascript' }));
  const worker = new Worker(workerUrl);
  const instance = new duckdb.AsyncDuckDB(new duckdb.VoidLogger(), worker);
  await instance.instantiate(bundle.mainModule, bundle.pthreadWorker);
  URL.revokeObjectURL(workerUrl);
  await instance.open({ query: { castDecimalToDouble: true, castTimestampToDate: true } });
  db = instance;
  conn = await db.connect();
}

// Remove comments and string literals, so that only identifiers are matched
function stripLiterals(sql) {
  return sql
    .replace(/--[^\n]*/g, ' ')
    .replace(/\/\*[\s\S]*?\*\//g, ' ')
    .replace(/'(?:[^']|'')*'/g, "''");
}

function referencedTables(sql) {
  const text = stripLiterals(sql);
  return catalogTables.filter((t) => t.pattern.test(text));
}

function ensureTable(entry) {
  if (!loads.has(entry.key)) {
    const promise = (async () => {
      const url = new URL(entry.info.path, location.href);
      url.searchParams.set('v', status.generated_at);
      const response = await fetch(url);
      if (!response.ok) throw new Error(`${entry.info.path} returned HTTP ${response.status}`);
      const buffer = new Uint8Array(await response.arrayBuffer());
      const file = `${entry.dataset}__${entry.table}.parquet`;
      await db.registerFileBuffer(file, buffer);
      await conn.query(`CREATE SCHEMA IF NOT EXISTS ${quoteIdent(entry.dataset)}`);
      await conn.query(`CREATE OR REPLACE VIEW ${quoteIdent(entry.dataset)}.${quoteIdent(entry.table)}`
        + ` AS SELECT * FROM read_parquet('${file}')`);
    })();
    promise.catch(() => loads.delete(entry.key));
    loads.set(entry.key, promise);
  }
  return loads.get(entry.key);
}

function jsonReplacer(key, value) {
  return typeof value === 'bigint' ? value.toString() : value;
}

function formatTimestamp(ms) {
  return new Date(ms).toISOString().replace('T', ' ').replace('Z', '').replace(/\.000$/, '');
}

function formatValue(value, type) {
  if (value === null || value === undefined) return null;
  if (typeof value === 'bigint') return value.toString();
  if (value instanceof Date) value = value.getTime();
  if (typeof value === 'number') {
    if (type.startsWith('Date32')) return new Date(value).toISOString().slice(0, 10);
    if (type.startsWith('Date64') || type.startsWith('Timestamp')) return formatTimestamp(value);
    return String(value);
  }
  if (typeof value === 'string' || typeof value === 'boolean') return String(value);
  if (value instanceof Uint8Array) {
    return Array.from(value.slice(0, 64), (b) => b.toString(16).padStart(2, '0')).join('');
  }
  if (typeof value.toJSON === 'function') return JSON.stringify(value.toJSON(), jsonReplacer);
  return JSON.stringify(value, jsonReplacer);
}

function toResult(table) {
  const fields = table.schema.fields.map((f) => ({ name: f.name, type: String(f.type) }));
  const vectors = fields.map((_, i) => table.getChildAt(i));
  const rows = [];
  for (let r = 0; r < table.numRows; r += 1) {
    rows.push(vectors.map((v, i) => formatValue(v ? v.get(r) : null, fields[i].type)));
  }
  return { fields, rows };
}

function renderResult(result) {
  const head = el('tr', {}, result.fields.map((f) => el('th', { scope: 'col', title: f.type }, f.name)));
  const shown = result.rows.slice(0, DISPLAY_LIMIT);
  const body = el('tbody', {}, shown.map((row) => el('tr', {}, row.map((value) => (value === null
    ? el('td', { class: 'null' }, 'NULL')
    : el('td', { title: value.length > 60 ? value.slice(0, 2000) : null }, value))))));
  const note = result.rows.length > DISPLAY_LIMIT
    ? el('p', { class: 'help' }, `Showing ${formatNumber(DISPLAY_LIMIT)} of ${formatNumber(result.rows.length)} rows.`)
    : null;
  results.replaceChildren(
    el('div', { class: 'panel scroll' }, el('table', { class: 'data' }, el('thead', {}, head), body)),
    note || '');
}

function csvCell(value) {
  if (value === null) return '';
  return /[",\n\r]/.test(value) ? `"${value.replace(/"/g, '""')}"` : value;
}

function downloadCsv() {
  if (!lastResult) return;
  const lines = [lastResult.fields.map((f) => csvCell(f.name)).join(',')];
  for (const row of lastResult.rows) lines.push(row.map(csvCell).join(','));
  const blob = new Blob([`${lines.join('\n')}\n`], { type: 'text/csv;charset=utf-8' });
  const link = el('a', { href: URL.createObjectURL(blob), download: 'query-result.csv' });
  document.body.append(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(link.href);
}

async function runQuery() {
  const sql = editor.value.trim();
  if (!sql || running || !conn) return;
  running = true;
  runButton.disabled = true;
  history.replaceState(null, '', `#sql=${encodeURIComponent(sql)}`);
  try {
    const pending = [];
    for (const entry of referencedTables(sql)) {
      if (!entry.loaded) pending.push(entry);
    }
    if (pending.length) {
      const bytes = pending.reduce((sum, t) => sum + t.info.size_bytes, 0);
      setStatus(`Loading ${pending.map((t) => t.key).join(', ')} (${formatBytes(bytes)})...`);
      await Promise.all(pending.map(async (entry) => {
        await ensureTable(entry);
        entry.loaded = true;
      }));
    }
    setStatus('Running...');
    const started = performance.now();
    const table = await conn.query(sql);
    const seconds = (performance.now() - started) / 1000;
    lastResult = toResult(table);
    renderResult(lastResult);
    downloadButton.disabled = false;
    setStatus(`${formatNumber(lastResult.rows.length)} rows, ${lastResult.fields.length} columns, ${seconds.toFixed(2)} s`);
  } catch (error) {
    lastResult = null;
    downloadButton.disabled = true;
    results.replaceChildren();
    setStatus(String(error.message || error), true);
  } finally {
    running = false;
    runButton.disabled = false;
  }
}

function setQuery(sql, run = false) {
  editor.value = sql;
  editor.focus();
  if (run) runQuery();
}

function insertAtCursor(text) {
  const { selectionStart, selectionEnd, value } = editor;
  editor.value = value.slice(0, selectionStart) + text + value.slice(selectionEnd);
  editor.selectionStart = editor.selectionEnd = selectionStart + text.length;
  editor.focus();
}

function previewSql(entry) {
  return `SELECT *\nFROM ${entry.key}\nLIMIT 100`;
}

function renderCatalog() {
  const container = document.getElementById('catalog');
  const groups = status.datasets.map((dataset) => {
    const entries = catalogTables.filter((t) => t.dataset === dataset.id);
    const items = entries.map((entry) => el('details', { class: 'table-entry', 'data-search': entry.search },
      el('summary', {}, el('span', {}, entry.table), el('span', { class: 'muted' }, formatNumber(entry.info.rows))),
      el('div', { class: 'table-body' },
        el('button', { class: 'button link', onclick: () => setQuery(previewSql(entry), true) }, 'Preview'),
        ' ',
        el('button', { class: 'button link', onclick: () => insertAtCursor(entry.key) }, 'Insert name'),
        el('ul', {}, entry.info.columns.map((c) => el('li', {},
          el('span', {}, c.name), el('span', { title: c.type }, c.type)))))));
    return el('details', { class: 'dataset-entry', open: true },
      el('summary', {}, el('span', { class: 'dataset-name' }, dataset.title), ' ',
        el('span', { class: 'mono small muted' }, dataset.id)),
      items);
  });
  container.replaceChildren(...groups);

  const filter = document.getElementById('catalog-filter');
  filter.addEventListener('input', () => {
    const query = filter.value.trim().toLowerCase();
    for (const group of container.querySelectorAll('.dataset-entry')) {
      let visible = 0;
      for (const item of group.querySelectorAll('.table-entry')) {
        item.hidden = Boolean(query) && !item.dataset.search.includes(query);
        if (!item.hidden) visible += 1;
      }
      group.hidden = visible === 0;
    }
  });
}

function buildExamples() {
  const examples = [];
  const withRows = catalogTables.filter((t) => t.info.rows > 0 && t.info.mode === 'window');
  if (withRows.length) {
    examples.push({ label: `Preview ${withRows[0].key}`, sql: previewSql(withRows[0]) });
    const largest = [...withRows].sort((a, b) => b.info.rows - a.info.rows)[0];
    examples.push({
      label: `Records per file date in ${largest.key}`,
      sql: `SELECT _file_date, count(*) AS records\nFROM ${largest.key}\nGROUP BY _file_date\nORDER BY _file_date`,
    });
  }
  // A table name that several datasets share, with a common column, for a query across datasets
  const byName = new Map();
  for (const entry of withRows) {
    if (!entry.info.columns.some((c) => c.name === 'source_id')) continue;
    if (!byName.has(entry.table)) byName.set(entry.table, []);
    byName.get(entry.table).push(entry);
  }
  const shared = [...byName.entries()].sort((a, b) => b[1].length - a[1].length)[0];
  if (shared && shared[1].length > 1) {
    const parts = shared[1].map((e) => `SELECT '${e.dataset}' AS dataset, source_id, count(*) AS records\nFROM ${e.key}\nGROUP BY ALL`);
    examples.push({
      label: `Records per source in ${shared[0]} across datasets`,
      sql: `${parts.join('\nUNION ALL\n')}\nORDER BY records DESC\nLIMIT 50`,
    });
  }
  for (const [index, example] of examples.entries()) {
    examplesSelect.append(el('option', { value: String(index) }, example.label));
  }
  examplesSelect.addEventListener('change', () => {
    const example = examples[Number(examplesSelect.value)];
    if (examplesSelect.value !== '' && example) setQuery(example.sql);
    examplesSelect.value = '';
  });
  return examples;
}

function initialQuery(examples) {
  const match = location.hash.match(/^#sql=(.*)$/s);
  if (match) {
    try {
      return { sql: decodeURIComponent(match[1]), run: true };
    } catch {
      // An invalid hash falls back to the example
    }
  }
  return { sql: examples[0]?.sql || 'SELECT 42 AS answer', run: false };
}

async function main() {
  const engine = initEngine();
  // The engine error is reported below; this avoids an unhandled rejection meanwhile
  engine.catch(() => {});
  try {
    status = await loadStatus();
  } catch (error) {
    renderChrome();
    renderLoadError(results, error);
    setStatus('');
    return;
  }
  renderChrome(status);
  for (const dataset of status.datasets) {
    for (const info of dataset.tables) {
      const key = `${dataset.id}.${info.table}`;
      catalogTables.push({
        dataset: dataset.id,
        table: info.table,
        key,
        info,
        loaded: false,
        search: [key, ...info.columns.map((c) => c.name)].join(' ').toLowerCase(),
        pattern: new RegExp(`(?:^|[^\\w"])"?${escapeRegExp(dataset.id)}"?\\s*\\.\\s*"?${escapeRegExp(info.table)}"?(?![\\w"])`, 'i'),
      });
    }
  }
  renderCatalog();
  const examples = buildExamples();
  const initial = initialQuery(examples);
  editor.value = initial.sql;

  try {
    await engine;
  } catch (error) {
    setStatus(`DuckDB could not be loaded: ${error.message || error}`, true);
    return;
  }
  setStatus('Ready');
  runButton.disabled = false;
  runButton.addEventListener('click', runQuery);
  downloadButton.addEventListener('click', downloadCsv);
  editor.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      runQuery();
    }
  });
  if (initial.run) runQuery();
}

main();
