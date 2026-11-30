// Health dashboard: one card per dataset with its status, key facts and checks.

import {
  LEVEL_LABELS, LEVEL_ORDER, STATUS_LABELS, el, formatNumber, formatTime, icon, loadStatus,
  relativeTime, renderChrome, renderLoadError, statusBadge,
} from './common.js';

// The build runs weekly; a status older than this means the build itself is not running
const STALE_BUILD_DAYS = 8;

function windowRecords(dataset) {
  return dataset.tables.filter((t) => t.mode === 'window').reduce((sum, t) => sum + t.rows, 0);
}

function renderSummary(status) {
  const datasets = status.datasets;
  const attention = datasets.filter((d) => d.status !== 'ok');
  const worst = attention.some((d) => d.status === 'error') ? 'error' : attention.length ? 'warning' : 'ok';
  const buildAgeDays = (Date.now() - new Date(status.generated_at).getTime()) / 86400000;

  const notices = [];
  if (buildAgeDays > STALE_BUILD_DAYS) {
    notices.push(el('div', { class: 'panel notice', role: 'status' }, icon('error'),
      el('div', {},
        el('div', { class: 'notice-title' }, `This status is ${Math.floor(buildAgeDays)} days old`),
        el('div', { class: 'muted' }, 'The weekly build has not completed since then. Check the workflow runs of this repository.'))));
  }

  const title = worst === 'ok'
    ? `All ${datasets.length} datasets are healthy and up to date`
    : `${attention.length} of ${datasets.length} datasets need attention`;
  const names = attention.map((d) => `${d.title} (${STATUS_LABELS[d.status].toLowerCase()})`).join(', ');
  notices.push(el('div', { class: 'panel notice', role: 'status' }, icon(worst),
    el('div', {},
      el('div', { class: 'notice-title' }, title),
      el('div', { class: 'muted' },
        names ? `${names}. ` : '',
        `Checked ${formatTime(status.generated_at)} (${relativeTime(status.generated_at)}).`))));

  const records = datasets.reduce((sum, d) => sum + windowRecords(d), 0);
  const tables = datasets.reduce((sum, d) => sum + d.tables.length, 0);
  const counts = { ok: 0, warning: 0, error: 0 };
  for (const d of datasets) counts[d.status] = (counts[d.status] || 0) + 1;
  const tile = (label, value) => el('div', { class: 'panel tile' },
    el('div', { class: 'tile-label' }, label), el('div', { class: 'tile-value' }, value));
  const tiles = el('div', { class: 'summary-row' },
    tile('Healthy', `${counts.ok} of ${datasets.length}`),
    tile('Need attention', formatNumber(counts.warning)),
    tile('Failing', formatNumber(counts.error)),
    tile('Tables', formatNumber(tables)),
    tile(`Records, last ${status.window_days} days`, formatNumber(records)));
  return [...notices, tiles];
}

// Allow line breaks after the dots and slashes of a repository name
function breakable(text) {
  return text.split(/(?<=[./])/).flatMap((part, i) => (i ? [el('wbr'), part] : [part]));
}

function renderCheck(check) {
  const text = el('div', {},
    check.url ? el('a', { href: check.url }, check.title) : check.title,
    check.detail ? el('span', { class: 'check-detail' }, check.detail) : null);
  return el('li', {}, icon(check.level, LEVEL_LABELS[check.level]), text);
}

function renderCard(dataset) {
  const checks = [...dataset.checks].sort((a, b) => LEVEL_ORDER[a.level] - LEVEL_ORDER[b.level]);
  const problems = checks.filter((c) => c.level === 'error' || c.level === 'warning');
  const others = checks.filter((c) => c.level === 'ok' || c.level === 'info');

  const success = dataset.last_success;
  const lastRun = dataset.last_run;
  const facts = el('dl', { class: 'facts' },
    el('dt', {}, 'Last successful run'),
    el('dd', {}, success
      ? el('a', { href: success.url, title: formatTime(success.updated_at) }, relativeTime(success.updated_at))
      : 'none found'),
    el('dt', {}, 'Last run'),
    el('dd', {}, lastRun
      ? [el('a', { href: lastRun.url, title: formatTime(lastRun.updated_at) }, relativeTime(lastRun.updated_at)),
        ` (${lastRun.conclusion || lastRun.status})`]
      : 'unknown'),
    el('dt', {}, 'Newest data'),
    el('dd', {}, dataset.newest_data_day
      ? `${dataset.newest_data_day} (${relativeTime(dataset.newest_data_day)})` : 'none'),
    el('dt', {}, 'Records in window'),
    el('dd', {}, `${formatNumber(windowRecords(dataset))} in ${dataset.tables.length} `
      + `table${dataset.tables.length === 1 ? '' : 's'}`),
    el('dt', {}, 'Schedule'),
    el('dd', {}, dataset.schedule));

  const sections = [];
  if (problems.length) sections.push(el('ul', { class: 'checks' }, problems.map(renderCheck)));
  if (others.length) {
    sections.push(el('details', { class: 'more' },
      el('summary', {}, `${others.length} further checks`),
      el('ul', { class: 'checks' }, others.map(renderCheck))));
  }

  return el('article', { class: 'panel card', id: dataset.id },
    el('div', { class: 'card-head' },
      el('div', {},
        el('h2', {}, el('a', { href: dataset.url }, dataset.title)),
        el('div', { class: 'muted small mono' }, breakable(dataset.repository))),
      statusBadge(dataset.status)),
    facts,
    ...sections,
    el('div', { class: 'card-links' },
      el('a', { href: `tables.html#${dataset.id}` }, 'Tables'),
      el('a', { href: dataset.workflow_url }, 'Pipeline runs'),
      dataset.commit ? el('a', { href: `${dataset.url}/commit/${dataset.commit.sha}` },
        `Commit ${dataset.commit.sha.slice(0, 7)}`) : null));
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
  content.replaceChildren(
    ...renderSummary(status),
    el('div', { class: 'cards' }, status.datasets.map(renderCard)));
}

main();
