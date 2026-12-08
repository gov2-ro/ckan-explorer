// Quality page drawings. Runs on the claude.ai Data runtime or on runtime.js (a static stand-in).
{
const fi = n => String(Math.round(+n)).replace(/\B(?=(\d{3})+(?!\d))/g, '.');
const f1 = n => { const p = (+n).toFixed(1).split('.'); return fi(p[0]) + ',' + p[1]; };
const fv = (v, f) => f === 'pct' ? f1(+v) + '%' : f === 'dec' ? f1(+v) : f === 'text' ? String(v) : fi(+v);
const de = n => n >= 20 && (n % 100 === 0 || n % 100 >= 20) ? ' de' : '';
const enc = s => String(s).replace(/%/g, '%25').replace(/&/g, '%26').replace(/=/g, '%3D');
const h = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const mark = (e, src, field, where) => { e.setAttribute('data-source', src); e.setAttribute('data-field', field); if (where) e.setAttribute('data-where', where); return e; };
const ready = (el, id) => {
  const r = dash.data(id);
  if (r.status === 'loading') return null;
  el.classList.remove('dash-skeleton');
  if (r.status !== 'ok') { el.replaceChildren(h('p', 'q-note', r.status === 'error' ? 'Datele acestei secțiuni nu s-au încărcat.' : '—')); return null; }
  return r.data;
};
const accent = () => dash.colors[0];
const trows = (el, id, n) => { const r = dash.data(id); if (r.status === 'ok') return r.data; el.replaceChildren();
  if (r.status === 'error') { const tr = h('tr'), td = h('td', 'q-note', 'Datele acestui tabel nu s-au încărcat.'); td.colSpan = n; tr.append(td); el.append(tr); } return null; };
const tip = (box) => { const t = h('div', 'q-tip'); t.hidden = true; box.append(t); return (ev, lines) => {
  if (!lines) { t.hidden = true; return; }
  t.replaceChildren(...lines.map((l, i) => i ? h('div', 'q-muted', l) : h('div', null, l)));
  t.hidden = false; const b = box.getBoundingClientRect(), r = ev.currentTarget.getBoundingClientRect();
  const x = Math.min(Math.max(0, r.left - b.left + r.width / 2 - 90), b.width - 200);
  t.style.left = x + 'px'; t.style.top = (r.top - b.top - t.offsetHeight - 6) + 'px'; }; };

dash.draw('v', el => {
  const r = dash.data(el.getAttribute('data-source'));
  if (r.status === 'loading') return;
  el.classList.remove('dash-skeleton');
  const m = (el.getAttribute('data-where') || '').split('=')[1];
  const row = r.status === 'ok' ? r.data.find(d => d.metric === m) : null;
  if (!row) { el.textContent = '—'; return; }
  const f = el.getAttribute('data-f');
  el.textContent = fv(row.valoare, f) + (el.hasAttribute('data-de') ? de(+row.valoare) : '');
});

dash.draw('sw', el => { el.style.background = accent(); });

dash.draw('funnel', el => {
  const d = ready(el, 'funnel'); if (!d) return;
  const max = Math.max(...d.map(x => +x.resurse));
  el.replaceChildren(...d.map(x => {
    const row = h('div', 'q-row');
    const track = h('div', 'q-track'), bar = h('div', 'q-bar');
    bar.style.width = (100 * x.resurse / max) + '%'; bar.style.background = accent(); track.append(bar);
    row.append(h('div', 'q-lab', x.pas), track, mark(h('div', 'q-val', fi(+x.resurse)), 'funnel', 'resurse', 'ord=' + x.ord));
    if (x.pierdute) {
      const sub = h('div', 'q-sub'); sub.append('ies ', mark(h('b', null, fi(+x.pierdute)), 'funnel', 'pierdute', 'ord=' + x.ord), ': ' + x.motiv);
      row.append(sub);
    }
    return row;
  }));
});

const TIER = {A: ['var(--color-ok)', 'gata pentru API'], B: ['var(--color-warn)', 'utilizabile cu verificare'], C: ['var(--color-bad)', 'nu se folosesc ca atare']};
dash.draw('tiers', el => {
  const d = ready(el, 'tiers'); if (!d) return;
  const stack = h('div', 'q-stack');
  stack.setAttribute('role', 'img'); stack.setAttribute('aria-label', d.map(x => 'nivel ' + x.nivel + ': ' + fi(+x.tabele) + ' tabele').join('; '));
  d.forEach(x => { const s = h('div'); s.style.flex = String(+x.tabele); s.style.background = TIER[x.nivel][0]; stack.append(s); });
  el.replaceChildren(stack, ...d.map(x => {
    const r = h('div', 'q-tier'), b = h('span', 'q-badge', x.nivel); b.style.background = TIER[x.nivel][0];
    const lab = h('div'); lab.append(h('div', null, TIER[x.nivel][1]), h('div', 'q-note', x.compunere));
    const v = h('div', 'q-val'); v.append(mark(h('b', null, fi(+x.tabele)), 'tiers', 'tabele', 'nivel=' + x.nivel), ' · ', mark(h('span', 'q-muted', f1(+x.procent) + '%'), 'tiers', 'procent', 'nivel=' + x.nivel));
    r.append(b, lab, v); return r;
  }));
});

dash.draw('hbars', el => {
  const id = el.getAttribute('data-source'), k = el.getAttribute('data-k'), n = el.getAttribute('data-n');
  const d = ready(el, id); if (!d) return;
  const max = Math.max(...d.map(x => +x[n]));
  el.replaceChildren(...d.map(x => {
    const row = h('div', 'q-row'), track = h('div', 'q-track'), bar = h('div', 'q-bar');
    bar.style.width = (100 * x[n] / max) + '%'; bar.style.background = x[k] === 'Alte motive' ? 'var(--cds-chart-muted)' : accent(); track.append(bar);
    row.append(h('div', 'q-lab', x[k]), track, mark(h('div', 'q-val', fi(+x[n])), id, n, k + '=' + enc(x[k])));
    return row;
  }));
});

const ST = {'reparat': 'var(--color-ok)', 'parțial': 'var(--color-warn)', 'marcat': 'var(--color-warn)', 'rămâne': 'var(--color-bad)'};
dash.draw('defects', el => {
  const d = trows(el, 'defects', 5); if (!d) return;
  el.replaceChildren(...d.map(x => {
    const tr = h('tr'); tr.setAttribute('data-key', enc(x.cheie));
    const td = (cls, l, ...kids) => { const c = h('td', cls); c.setAttribute('data-l', l); c.append(...kids); return c; };
    const cb = h('div', 'q-cellbar'), track = h('div', 'q-track'), bar = h('div', 'q-bar');
    bar.style.width = x.procent + '%'; bar.style.background = accent(); track.append(bar); cb.append(track, h('span', 'q-val', f1(+x.procent) + '%'));
    const st = h('span'); const dot = h('i', 'q-dot'); dot.style.background = ST[x.stare] || 'var(--cds-chart-muted)';
    st.append(dot, x.stare + ': ' + x.ce_face_parserul);
    tr.append(td(null, 'Defect', x.defect), td('n', 'Tabele', fi(+x.tabele)), td(null, 'Din toate tabelele', cb), td('n', 'Din ele, la nivelul A', fi(+x.in_nivel_a)), td(null, 'Parserul', st));
    return tr;
  }));
});

dash.draw('orgs', el => {
  const d = ready(el, 'orgs'); if (!d) return;
  el.replaceChildren(); const show = tip(el);
  d.forEach(x => {
    const row = h('div', 'q-row org'), track = h('div', 'q-track'), bar = h('div', 'q-bar');
    bar.style.width = x.procent_a + '%'; bar.style.background = accent(); track.append(bar);
    const w = 'cod=' + enc(x.cod);
    row.tabIndex = 0;
    row.append(h('div', 'q-lab', x.organizatie), track, mark(h('div', 'q-val', f1(+x.procent_a) + '%'), 'orgs', 'procent_a', w), mark(h('div', 'q-val q-muted q-n2', fi(+x.tabele)), 'orgs', 'tabele', w));
    const lines = () => [x.organizatie, fi(+x.nivel_a) + ' din ' + fi(+x.tabele) + ' tabele la nivelul A', 'defect frecvent: ' + (x.defect_principal || '—'), 'ultima actualizare: ' + x.ultima_actualizare];
    row.onmouseenter = row.onfocus = ev => show(ev, lines());
    row.onmouseleave = row.onblur = ev => show(ev, null);
    el.append(row);
  });
});

dash.draw('drift', el => {
  const d = trows(el, 'drift', 4); if (!d) return;
  el.replaceChildren(...d.map(x => {
    const tr = h('tr'); tr.setAttribute('data-key', enc(x.url));
    const td = (cls, l, ...kids) => { const c = h('td', cls); c.setAttribute('data-l', l); c.append(...kids); return c; };
    const s = h('div'); s.append(h('div', null, x.serie), h('div', 'q-note', x.de_la + ' – ' + x.pana_la));
    if (/^https?:\/\//.test(x.url)) { const a = h('a', 'q-note', 'un fișier'); a.href = x.url; a.target = '_blank'; a.rel = 'noopener'; s.append(a); }
    tr.append(td(null, 'Serie', s), td(null, 'Instituție', x.organizatie.length <= 6 ? x.organizatie.toUpperCase() : x.organizatie), td('n', 'Tabele', fi(+x.membri)), td(null, 'Schimbări', (() => { const w = h('div'); w.append(...x.schimbari.split(' · ').map(t => h('code', null, t))); return w; })()));
    return tr;
  }));
});

dash.draw('cols', el => {
  const id = el.getAttribute('data-source'), f = el.getAttribute('data-field'), mode = el.getAttribute('data-mode');
  const d = ready(el, id); if (!d) return;
  const max = Math.max(...d.map(x => +x[f])), top = d.find(x => +x[f] === max);
  const box = h('div', 'q-cols'); box.setAttribute('role', 'img');
  box.setAttribute('aria-label', d.map(x => x.an + ': ' + fi(+x[f])).join('; '));
  el.replaceChildren(box); const show = tip(box);
  d.forEach((x, i) => {
    const c = h('div', 'q-col'), bar = h('i');
    const hot = mode === 'max' ? x === top : +x.an >= 2025;
    bar.style.height = (100 * x[f] / max) * 0.86 + '%'; bar.style.background = hot ? accent() : 'var(--cds-chart-muted)';
    if (x === top || i === d.length - 1) c.append(mark(h('em', null, fi(+x[f])), id, f, 'an=' + x.an));
    c.append(bar, h('span', null, i % 2 && d.length > 10 && el.clientWidth < 420 ? '' : "'" + String(x.an).slice(2)));
    c.tabIndex = 0;
    c.onmouseenter = c.onfocus = ev => show(ev, [x.an + ': ' + fi(+x[f])]);
    c.onmouseleave = c.onblur = ev => show(ev, null);
    box.append(c);
  });
});

dash.draw('labels', el => {
  const d = ready(el, 'labels'); if (!d) return;
  el.replaceChildren(...d.map(x => {
    const row = h('div', 'q-row wide'), stack = h('div', 'q-stack');
    stack.style.margin = '0'; stack.style.height = '14px';
    [['da', 'var(--color-ok)'], ['partial', 'var(--color-warn)'], ['nu', 'var(--color-bad)']].forEach(([k, c]) => { if (+x[k]) { const s = h('div'); s.style.flex = String(+x[k]); s.style.background = c; stack.append(s); } });
    stack.setAttribute('role', 'img'); stack.setAttribute('aria-label', x.esantion + ': ' + x.da + ' da, ' + x.partial + ' parțial, ' + x.nu + ' nu');
    const v = h('div', 'q-val'); v.append(mark(h('b', null, f1(+x.procent_da) + '%'), 'labels', 'procent_da', 'esantion=' + enc(x.esantion)), h('span', 'q-muted', ' din ' + x.tabele));
    row.append(h('div', 'q-lab', x.esantion), stack, v); return row;
  }));
});

dash.draw('runs', el => {
  const d = trows(el, 'runs', 5); if (!d) return;
  el.replaceChildren(...d.map(x => {
    const tr = h('tr'); tr.setAttribute('data-key', enc(x.rulare));
    tr.append(h('td', null, x.rulare), h('td', 'n', fi(+x.intrebari)), h('td', 'n', fi(+x.corecte_de_mana)), h('td', 'n', f1(+x.procent) + '%'), h('td', 'n', (+x.apeluri_medii).toFixed(2).replace('.', ',')));
    return tr;
  }));
});
}
