import { el } from './dom.js';
import { fmtCell, LONG_CELL } from './state.js';

// A data cell: one line with an ellipsis (CSS). A long text has the full text in `title` and expands on a click or on Enter.
export function cellNode(v, numeric) {
  const text = fmtCell(v);
  const td = el('td', { class: numeric ? 'g2-cell-num' : null, text });
  if (text.length > LONG_CELL) {
    td.classList.add('long');
    td.title = text;
    td.tabIndex = 0;
    td.setAttribute('aria-expanded', 'false');
    const toggle = () => { const open = td.classList.toggle('expanded'); td.setAttribute('aria-expanded', String(open)); };
    td.addEventListener('click', toggle);
    td.addEventListener('keydown', (ev) => { if (ev.key === 'Enter') { ev.preventDefault(); toggle(); } });
  }
  return td;
}

// A plain result grid (SQL page). columns: names; rows: arrays of values.
export function simpleGrid(columns, rows, caption) {
  const num = columns.map((_, i) => rows.some((r) => typeof r[i] === 'number') && rows.every((r) => r[i] === null || typeof r[i] === 'number'));
  return el('div', { class: 'g2-table-wrap grid-wrap', role: 'region', 'aria-label': caption, tabindex: '0' },
    el('table', { class: 'g2-table' },
      el('caption', { class: 'sr-only', text: caption }),
      el('thead', null, el('tr', null, columns.map((c, i) => el('th', { scope: 'col', class: num[i] ? 'g2-cell-num' : null, text: c })))),
      el('tbody', null, rows.map((r) => el('tr', null, r.map((v, i) => cellNode(v, num[i])))))));
}
