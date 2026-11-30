// Shared helpers of the monitoring pages: status loading, formatting and status icons.

export const STATUS_URL = 'data/status.json';

const ICON_PATHS = {
  ok: '<circle cx="8" cy="8" r="7.5" fill="currentColor"/>'
    + '<path d="M4.7 8.3l2.2 2.2 4.4-4.5" fill="none" stroke="var(--icon-ink)" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>',
  warning: '<path d="M8 1.2l7.2 13.3H.8z" fill="currentColor" stroke="currentColor" stroke-width="1" stroke-linejoin="round"/>'
    + '<path d="M8 6v4" stroke="var(--warning-icon-ink)" stroke-width="1.8" stroke-linecap="round"/>'
    + '<circle cx="8" cy="12.3" r="1" fill="var(--warning-icon-ink)"/>',
  error: '<rect x="0.5" y="0.5" width="15" height="15" rx="3.5" fill="currentColor"/>'
    + '<path d="M5.2 5.2l5.6 5.6M10.8 5.2l-5.6 5.6" stroke="var(--icon-ink)" stroke-width="1.8" stroke-linecap="round"/>',
  info: '<circle cx="8" cy="8" r="7.5" fill="currentColor"/>'
    + '<path d="M8 7.2v4.3" stroke="var(--icon-ink)" stroke-width="1.8" stroke-linecap="round"/>'
    + '<circle cx="8" cy="4.6" r="1" fill="var(--icon-ink)"/>',
};

export const STATUS_LABELS = { ok: 'Healthy', warning: 'Needs attention', error: 'Failing' };
export const LEVEL_LABELS = { ok: 'Passed', info: 'Note', warning: 'Warning', error: 'Error' };
export const LEVEL_ORDER = { error: 0, warning: 1, info: 2, ok: 3 };

/**
 * Create an element with attributes and children; strings become text nodes.
 * @param {string} tag
 * @param {Object<string, any>} [attrs]
 * @param {...(Node|string|number|null|undefined)} children
 * @returns {HTMLElement}
 */
export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === 'class') node.className = value;
    else if (key === 'text') node.textContent = value;
    else if (key.startsWith('on') && typeof value === 'function') node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? '' : String(value));
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

/**
 * Status icon; the label is given by the surrounding text, so the icon is hidden from
 * screen readers unless a title is passed.
 * @param {string} level ok, info, warning or error
 * @param {string} [title]
 * @returns {HTMLElement}
 */
export function icon(level, title) {
  const span = el('span', { class: `icon icon-${level}` });
  const label = title ? ` role="img" aria-label="${title.replace(/"/g, '&quot;')}"` : ' aria-hidden="true"';
  span.innerHTML = `<svg viewBox="0 0 16 16"${label}>${ICON_PATHS[level] || ICON_PATHS.info}</svg>`;
  return span;
}

/**
 * Badge with icon and label for the status of a dataset.
 * @param {string} status ok, warning or error
 * @returns {HTMLElement}
 */
export function statusBadge(status) {
  return el('span', { class: 'badge' }, icon(status), STATUS_LABELS[status] || status);
}

/**
 * Load data/status.json, bypassing stale caches.
 * @returns {Promise<Object>}
 */
export async function loadStatus() {
  const response = await fetch(STATUS_URL, { cache: 'no-cache' });
  if (!response.ok) throw new Error(`${STATUS_URL} returned HTTP ${response.status}`);
  return response.json();
}

const numberFormat = new Intl.NumberFormat('en-US');

/** @param {number} n @returns {string} */
export function formatNumber(n) {
  return numberFormat.format(n);
}

/** @param {number} bytes @returns {string} */
export function formatBytes(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

/**
 * Format a timestamp in UTC, e.g. 2026-11-27 09:53 UTC.
 * @param {string} iso
 * @returns {string}
 */
export function formatTime(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return `${d.toISOString().slice(0, 16).replace('T', ' ')} UTC`;
}

/**
 * Relative time such as "3 days ago" or "5 hours ago".
 * @param {string} iso Timestamp or date.
 * @param {Date} [now]
 * @returns {string}
 */
export function relativeTime(iso, now = new Date()) {
  const then = new Date(iso.length === 10 ? `${iso}T00:00:00Z` : iso);
  const seconds = (now.getTime() - then.getTime()) / 1000;
  if (Number.isNaN(seconds)) return '';
  const abs = Math.abs(seconds);
  const units = [['day', 86400], ['hour', 3600], ['minute', 60]];
  for (const [unit, size] of units) {
    if (abs >= size) {
      const n = Math.floor(abs / size);
      const text = `${n} ${unit}${n === 1 ? '' : 's'}`;
      return seconds >= 0 ? `${text} ago` : `in ${text}`;
    }
  }
  return 'just now';
}

/**
 * Mark the current page in the navigation and fill the footer.
 * @param {Object} [status] Contents of status.json.
 */
export function renderChrome(status) {
  const page = document.body.dataset.page;
  for (const link of document.querySelectorAll('.site-nav a')) {
    if (link.dataset.page === page) link.setAttribute('aria-current', 'page');
  }
  const footer = document.querySelector('.site-footer');
  if (!footer || !status) return;
  footer.replaceChildren(
    `Built ${formatTime(status.generated_at)} from the records of the last ${status.window_days} days `
      + `(since ${status.window_start}). `,
    status.run_url ? el('a', { href: status.run_url }, 'Build run') : '',
  );
}

/**
 * Show an error message in place of the page content.
 * @param {HTMLElement} container
 * @param {Error} error
 */
export function renderLoadError(container, error) {
  container.replaceChildren(
    el('div', { class: 'panel notice' }, icon('error'),
      el('div', {},
        el('div', { class: 'notice-title' }, 'The status file could not be loaded'),
        el('div', { class: 'muted' }, String(error.message || error)))),
  );
}

/**
 * Build a link to the SQL console with a prefilled query.
 * @param {string} sql
 * @returns {string}
 */
export function sqlLink(sql) {
  return `sql.html#sql=${encodeURIComponent(sql)}`;
}
