import { el, clear, getJson, showError } from './dom.js';
import { confidenceInfo, statusText, safeHttps, plural, fmtInt } from './state.js';

const $ = (id) => document.getElementById(id);

function crumbs(d) {
  const items = [el('li', null, el('a', { class: 'g2-link-quiet', href: '/', text: 'Acasă' }))];
  if (d.organization_name) items.push(el('li', null, el('a', { class: 'g2-link-quiet', href: `/?org=${encodeURIComponent(d.organization_name)}`, text: d.organization || d.organization_name })));
  items.push(el('li', { 'aria-current': 'page', text: d.title || d.name }));
  clear($('crumbs'), items);
}

function tableRow(t) {
  const c = confidenceInfo(t.confidence);
  return el('li', null,
    el('a', { href: `/table.html?id=${t.table_id}`, text: t.sheet_name || `foaia ${t.sheet_index + 1}` }),
    ` · ${fmtInt(t.rows)} rânduri × ${fmtInt(t.columns)} coloane `,
    el('strong', { class: 'g2-tag', 'data-tone': c.tone, text: `${c.word} (${t.confidence.toFixed(2)})` }));
}

function resourceBlock(r) {
  const link = safeHttps(r.url);
  const fmt = [r.format ? `declarat: ${r.format}` : null, r.real_format ? `real: ${r.real_format}` : null].filter(Boolean).join(' · ');
  const status = r.status === 'ok' ? `are ${plural(r.tables.length, 'tabel', 'tabele')}` : statusText(r.status);
  return el('section', { class: 'card', id: r.id },
    el('h3', { class: 'g2-heading-item', text: r.name || r.id }),
    el('p', { class: 'g2-text-meta' }, fmt || 'format necunoscut', ' · ', el('strong', { text: status }), link ? [' · ', el('a', { href: link, rel: 'noopener noreferrer', text: 'fișierul pe data.gov.ro' })] : null),
    r.tables.length ? el('ul', { class: 'plain' }, r.tables.map(tableRow)) : null);
}

async function init() {
  const name = new URLSearchParams(location.search).get('name');
  const out = $('out');
  if (!name) { showError(out, 'Lipsește numele setului de date.'); return; }
  let d;
  try { d = await getJson(`/v1/datasets/${encodeURIComponent(name)}`); } catch (e) { showError(out, e); return; }
  document.title = `${d.title || d.name} · Explorator data.gov.ro`;
  crumbs(d);
  const portal = safeHttps(d.source && d.source.dataset_url);
  clear(out,
    el('h1', { class: 'g2-heading-page', text: d.title || d.name }),
    el('dl', { class: 'g2-summary-list' },
      el('div', null, el('dt', { text: 'Organizație' }), el('dd', { text: d.organization || '—' })),
      el('div', null, el('dt', { text: 'Licență' }), el('dd', { text: (d.source && d.source.licence) || '—' })),
      el('div', null, el('dt', { text: 'Ultima modificare' }), el('dd', { text: String(d.metadata_modified || '—').slice(0, 10) })),
      portal ? el('div', null, el('dt', { text: 'Pe portal' }), el('dd', null, el('a', { href: portal, rel: 'noopener noreferrer', text: portal }))) : null),
    d.notes ? el('div', { class: 'notes', text: d.notes }) : null,
    el('h2', { class: 'g2-heading-section', text: 'Fișiere' }),
    d.resources.length ? d.resources.map(resourceBlock) : el('p', { text: 'Setul nu are fișiere.' }));
  if (location.hash) { const t = document.getElementById(decodeURIComponent(location.hash.slice(1))); if (t) t.scrollIntoView(); }
}
init();
