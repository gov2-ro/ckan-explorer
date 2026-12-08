// A static stand-in for the claude.ai Data runtime: page.js runs unchanged on the site.
// It reads csv/<file>.csv (tab-separated), then runs each dash.draw function on its data-draw elements.
window.dash = (() => {
  const FILES = {summary: 'summary', funnel: 'funnel', tiers: 'tiers', not_a: 'not-tier-a', defects: 'defects', orgs: 'organizations',
    series: 'series', drift: 'drift-examples', fresh: 'freshness', formats: 'format-labels', encoding: 'csv-encoding',
    labels: 'labels', runs: 'question-runs', licences: 'licences'};
  const store = {}, draws = [];
  const cell = v => v.length > 1 && v[0] === '"' && v.endsWith('"') ? v.slice(1, -1).replace(/""/g, '"') : v;
  const parse = t => {
    const ls = t.replace(/\r/g, '').split('\n').filter(l => l), cols = ls[0].split('\t');
    return ls.slice(1).map(l => { const v = l.split('\t'), o = {}; cols.forEach((c, i) => { o[c] = cell(v[i] || ''); }); return o; });
  };
  const run = () => draws.forEach(([name, fn]) => document.querySelectorAll('[data-draw="' + name + '"]').forEach(el => {
    try { fn(el); } catch (e) { console.error('draw ' + name, e); }
  }));
  for (const [id, f] of Object.entries(FILES)) {
    store[id] = {status: 'loading', data: []};
    fetch('csv/' + f + '.csv')
      .then(r => r.ok ? r.text() : Promise.reject(new Error('HTTP ' + r.status)))
      .then(t => { store[id] = {status: 'ok', data: parse(t)}; }, e => { console.error(id, e); store[id] = {status: 'error', data: []}; })
      .then(run);
  }
  let timer;
  addEventListener('resize', () => { clearTimeout(timer); timer = setTimeout(run, 150); });
  document.addEventListener('DOMContentLoaded', run);
  return {data: id => store[id] || {status: 'missing', data: []}, draw: (name, fn) => { draws.push([name, fn]); }, colors: ['var(--q-accent)']};
})();
