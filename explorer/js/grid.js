import { el } from './dom.js';
import { fmtCell } from './state.js';

// A plain result grid (SQL page). columns: names; rows: arrays of values.
export function simpleGrid(columns, rows, caption) {
  const num = columns.map((_, i) => rows.some((r) => typeof r[i] === 'number') && rows.every((r) => r[i] === null || typeof r[i] === 'number'));
  return el('div', { class: 'g2-table-wrap grid-wrap', role: 'region', 'aria-label': caption, tabindex: '0' },
    el('table', { class: 'g2-table' },
      el('caption', { class: 'sr-only', text: caption }),
      el('thead', null, el('tr', null, columns.map((c, i) => el('th', { scope: 'col', class: num[i] ? 'g2-cell-num' : null, text: c })))),
      el('tbody', null, rows.map((r) => el('tr', null, r.map((v, i) => el('td', { class: num[i] ? 'g2-cell-num' : null, text: fmtCell(v) })))))));
}
