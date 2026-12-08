"""Build the data-quality page (P13) from the JSON of tools/quality-report.py.

The page source is explorer/calitate/ (index.html, page.css, page.js); the API serves it at /calitate/.
This script writes the data files of the page, explorer/calitate/csv/*.csv (tab-separated, one per chart).
With --artifact FILE, it also writes the page as one HTML file for the claude.ai Data artifact
(the markup between the page markers of index.html, with page.css and page.js inline).

Usage: python tools/quality-page.py docs/quality/quality-v5.json [--csv-dir DIR] [--artifact FILE]
"""
import argparse, json, re, csv, os
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = os.path.join(ROOT, 'explorer', 'calitate')
ap = argparse.ArgumentParser(description='Build the data-quality page from the quality report JSON.')
ap.add_argument('json', help='output of tools/quality-report.py')
ap.add_argument('--csv-dir', default=os.path.join(PAGE, 'csv'), help='where to write the CSV files (default: explorer/calitate/csv)')
ap.add_argument('--artifact', help='also write the page as one HTML file for the claude.ai Data artifact')
args = ap.parse_args()
d = json.load(open(args.json)); out = args.csv_dir
os.makedirs(out, exist_ok=True)
def w(name, cols, rows):
    with open(os.path.join(out, name.replace('.tsv', '.csv')), 'w', newline='') as f:
        t = csv.writer(f, delimiter='\t', lineterminator='\n'); t.writerow(cols)
        for r in rows: t.writerow([('' if v is None else v) for v in r])
ro = lambda n: '{:,}'.format(n).replace(',', '.')
pct = lambda a, b: round(100.0 * a / b, 1) if b else None
F = d['funnel']; S = {s['step'].split(' (')[0]: s for s in F['steps']}
# 1. funnel of resources (files)
lr = S['in download scope']['lost_reasons']
since = d['meta'].get('since', '2025-01-01')
LR = []
for k, v in lr.items():
    m = re.match(r'dataset has no resource created since (\d{4})', k)
    LR.append('%s %s' % (ro(v), 'în seturi fără resursă nouă din ' + m.group(1) if m else {'known size over 10 MB': 'peste 10 MB', 'no URL': 'fără adresă'}.get(k, k)))
dl = S['downloaded']['lost_reasons']; dl_large = sum(v for k, v in dl.items() if k.startswith('too_large'))
pr = S['parsed with one table or more']['lost_reasons']
PK = {}
for k, v in pr.items():
    c = ('pagini HTML' if 'html' in k else 'documente Word' if re.search(r':docx?\b', k) else 'nu se pot deschide' if ' error ' in k
         else 'fără tabel' if k.endswith('no_table no_table') else 'alte formate (PDF, XML, arhive)')
    PK[c] = PK.get(c, 0) + v
w('funnel.tsv', ['ord', 'pas', 'resurse', 'pierdute', 'motiv'], [
 [1, 'Resurse în catalog', S['resources']['count'], '', ''],
 [2, 'Declarate tabelare (CSV, XLS, XLSX, ODS)', S['tabular resources']['count'], S['tabular resources']['lost_before'], 'alte formate: XML, PDF, TXT, NetCDF și altele'],
 [3, ('De descărcat (fișier sub 10 MB)' if since[:4] <= '1900' else 'De descărcat (set cu resursă nouă din %s, fișier sub 10 MB)' % since[:4]), S['in download scope']['count'], S['in download scope']['lost_before'], '; '.join(LR)],
 [4, 'Descărcate', S['downloaded']['count'], S['downloaded']['lost_before'], '%d prea mari; %d erori HTTP sau de rețea' % (dl_large, S['downloaded']['lost_before'] - dl_large)],
 [5, 'Citite, cu cel puțin un tabel', S['parsed with one table or more']['count'], S['parsed with one table or more']['lost_before'],
  '; '.join('%s %s' % (ro(v), k) for k, v in sorted(PK.items(), key=lambda x: -x[1]))]])
# 2. tiers by kind
KIND = {'data': 'date', 'lookup': 'nomenclator', 'layout': 'machetă', 'fragment': 'fragment', 'text': 'text'}
kt = {}
for s in F['tables_by_kind_tier']:
    k, n = s.split(': '); kind, tier = k.split('/'); kt.setdefault(tier, []).append((KIND[kind], int(n)))
total = S['tables']['count']
w('tiers.tsv', ['nivel', 'tabele', 'procent', 'compunere'], [
 [t, F['tier_counts'][t], pct(F['tier_counts'][t], total), '; '.join('%s %s' % (k, ro(n)) for k, n in sorted(kt[t], key=lambda x: -x[1]))] for t in 'ABC'])
# 3. why not tier A (first reason, merged)
RS = [(r'^B: confidence|^C: confidence', 'Scor de încredere sub prag'),
      (r'^fragment: no header', 'Fragment fără antet'), (r'^fragment: N data rows', 'Fragment de 1 sau 2 rânduri'),
      (r'columns are dates|years_as_columns|headers are periods', 'Ani, luni sau date ca nume de coloane'),
      (r'^lookup:', 'Nomenclator, fără valori măsurate'), (r'transposed', 'Tabel transpus'),
      (r'merged cell', 'Celulă comasată necompletată'), (r'taken from a data row', 'Antet luat dintr-un rând de date'),
      (r'have no header', 'Coloane fără antet'), (r'^text:', 'Text lung, puține numere'), (r'amounts as text', 'Sume scrise ca text'),
      (r'ambiguous numbers', 'Numere ambigue (virgulă sau punct)'), (r'lost letter', 'Litere pierdute în antet')]
st = S['tier A tables']; agg = {}
for k, v in st['lost_reasons'].items():
    lab = next((l for p, l in RS if re.search(p, k)), 'Alte motive'); agg[lab] = agg.get(lab, 0) + v
agg['Alte motive'] = agg.get('Alte motive', 0) + st['lost_before'] - sum(st['lost_reasons'].values())
rows = sorted([[l, n] for l, n in agg.items() if n and l != 'Alte motive'], key=lambda r: -r[1]) + ([['Alte motive', agg['Alte motive']]] if agg['Alte motive'] else [])
w('not-tier-a.tsv', ['motiv', 'tabele'], rows)
# 4. defects and what the parser does
ACT = {'title_rows': ('reparat', 'elimină rândurile de titlu'), 'lost_header_cells': ('parțial', 'numește coloana col_N; scorul scade'),
 'merged_or_multi_row_header': ('reparat', 'unește rândurile de antet'), 'wide_sparse': ('parțial', 'mută coloanele goale în note'),
 'totals_rows': ('marcat', 'păstrează rândul și îl marchează ca total'), 'notes_below': ('reparat', 'mută notele în metadate'),
 'category_written_once': ('reparat', 'completează categoria în jos'), 'dash_or_na_for_empty': ('reparat', 'transformă liniuța în celulă goală'),
 'code_rows': ('reparat', 'elimină rândul de coduri'), 'transposed_or_years_as_columns': ('rămâne', 'tabelul rămâne în afara nivelului A'),
 'numbers_stored_as_text': ('reparat', 'convertește în număr'), 'romanian_number_format': ('reparat', 'convertește formatul românesc'),
 'header_taken_from_data': ('rămâne', 'tabelul trece la nivelul B'), 'amounts_as_text_left': ('rămâne', 'tabelul trece la nivelul B'),
 'ambiguous_numbers': ('rămâne', 'tabelul trece la nivelul B'), 'lost_letters_in_header': ('rămâne', 'tabelul trece la nivelul B'),
 'english_number_format': ('reparat', 'convertește formatul englezesc'), 'csv_rows_lost_then_recovered': ('reparat', 'recuperează rândurile')}
LAB = {'title_rows': 'Rânduri de titlu deasupra antetului', 'lost_header_cells': 'Celule goale în antet', 'merged_or_multi_row_header': 'Antet pe mai multe rânduri sau comasat',
 'wide_sparse': 'Coloane goale sau aproape goale', 'totals_rows': 'Rând de total printre date', 'notes_below': 'Note sub date',
 'category_written_once': 'Categorie scrisă o singură dată', 'dash_or_na_for_empty': 'Liniuță, n/a sau IE în loc de gol',
 'code_rows': 'Rând de coduri sub antet', 'transposed_or_years_as_columns': 'Tabel transpus sau ani pe coloane',
 'numbers_stored_as_text': 'Numere scrise ca text', 'romanian_number_format': 'Numere în format românesc',
 'header_taken_from_data': 'Antet luat dintr-un rând de date', 'amounts_as_text_left': 'Sume rămase text',
 'ambiguous_numbers': 'Numere ambigue', 'lost_letters_in_header': 'Litere pierdute în antet (codificare)',
 'english_number_format': 'Numere în format englezesc', 'csv_rows_lost_then_recovered': 'Rânduri CSV recuperate'}
C = d['defects']['classes']
w('defects.tsv', ['cheie', 'defect', 'tabele', 'procent', 'in_nivel_a', 'stare', 'ce_face_parserul'],
  sorted([[k, LAB[k], v['tables'], v['share_of_tables'], v['tables_tier_a'], ACT[k][0], ACT[k][1]] for k, v in C.items() if v['tables']], key=lambda r: -r[2]))
# 5. organizations with 20 tables or more
O = [o for o in d['organizations']['all'] if o['tables'] >= 20]
w('organizations.tsv', ['organizatie', 'cod', 'seturi', 'tabele', 'nivel_a', 'procent_a', 'defect_principal', 'ultima_actualizare'],
  sorted([[o['title'], o['organization'], o['datasets'], o['tables'], o['tier_a'], o['tier_a_share'], LAB.get(o['top_defects'][0]['defect'], o['top_defects'][0]['defect']) if o['top_defects'] else '', o['last_update']] for o in O], key=lambda r: (-r[5], -r[3])))
# 6. series
s = d['series']; h = s['header_drift']; df = s['duplicate_files']
w('series.tsv', ['metric', 'valoare'], [[k, v] for k, v in [
 ('serii', s['series']), ('membri', s['members']), ('membri_median', s['members_per_series']['median']), ('membri_max', s['members_per_series']['max']),
 ('serii_10_plus', s['members_per_series']['series_with_10_or_more']), ('serii_intre_seturi', s['series_across_datasets']),
 ('serii_cu_deriva', h['series_with_drift']), ('coloane_adaugate', h['columns_added']), ('coloane_eliminate', h['columns_removed']), ('coloane_redenumite', h['columns_renamed']),
 ('grupuri_fisiere_identice', df['groups']), ('fisiere_in_plus', df['surplus_files']), ('membri_perioada_dubla', s['duplicate_period_members']),
 ('membri_continut_repetat', s['repeated_content_members']), ('serii_cu_continut_repetat', s['series_with_repeated_content'])]])
ex = [e for e in h['examples'] if e['members'] >= 5][:4]
ORGT = {o['organization']: o['title'] for o in d['organizations']['all']}
def ch(x):
    a, c = x.split(': ', 1); return {'added': '+ ', 'removed': '− ', 'renamed': '~ '}.get(a, a + ' ') + c
w('drift-examples.tsv', ['serie', 'organizatie', 'membri', 'de_la', 'pana_la', 'schimbari', 'url'],
  [[e['title'], ORGT.get(e['organization'], e['organization']), e['members'], e['first_period'], e['last_period'], ' · '.join(ch(x) for x in e['drift'][:4]), e['example_url']] for e in ex])
# 7. freshness
fr = d['freshness']; yrs = sorted(set(fr['resources_by_last_modified_year']) | set(fr['datasets_by_latest_update_year']))
w('freshness.tsv', ['an', 'resurse_modificate', 'seturi_ultima_actualizare'],
  [[y, fr['resources_by_last_modified_year'].get(y, 0), fr['datasets_by_latest_update_year'].get(y, 0)] for y in yrs])
# 8. formats and encoding
fm = d['formats']; KN = {'XLSX -> xls': 'etichetă XLSX, fișier XLS', 'XLS -> xlsx': 'etichetă XLS, fișier XLSX', 'XLSX -> ods': 'etichetă XLSX, fișier ODS',
 'CSV -> xlsx': 'etichetă CSV, fișier XLSX', 'XLS -> text': 'etichetă XLS, fișier text', 'CSV -> html': 'etichetă CSV, pagină HTML',
 'XLSX -> docx': 'etichetă XLSX, fișier DOCX', 'XLS -> html': 'etichetă XLS, pagină HTML'}
DET = {'xls': 'fișier XLS', 'xlsx': 'fișier XLSX', 'ods': 'fișier ODS', 'text': 'fișier text (CSV)', 'html': 'pagină HTML', 'doc': 'document Word',
       'docx': 'document Word', 'pdf': 'fișier PDF', 'xml': 'fișier XML', 'zip-bad': 'arhivă stricată'}
kinds = sorted(fm['wrong_label_by_kind'].items(), key=lambda x: -x[1])
rows = [[KN.get(k) or 'etichetă %s, %s' % (k.split(' -> ')[0], DET.get(k.split(' -> ')[-1], k.split(' -> ')[-1])), v] for k, v in kinds[:8]]
if kinds[8:]:
    rows.append(['alte combinații', sum(v for _, v in kinds[8:])])
w('format-labels.tsv', ['tip', 'fisiere'], rows)
ce = fm['csv_encoding']['counts']; EN = {'ascii only': 'doar ASCII', 'not utf-8 (single-byte code page, for example cp1250)': 'nu este UTF-8 (de exemplu cp1250)',
 'utf-8 with BOM': 'UTF-8 cu BOM', 'utf-8': 'UTF-8 fără BOM', 'utf-16': 'UTF-16'}
w('csv-encoding.tsv', ['codificare', 'fisiere'], [[EN.get(k, k), v] for k, v in sorted(ce.items(), key=lambda x: -x[1])])
# 9. usability
SP = {'fresh-seed19': 'Eșantion nou (parser v5)', 'holdout-seed17': 'Eșantion de control (v5)', 'holdout-seed13': 'Eșantion de control (parser vechi)', 'tuning-seed11': 'Eșantion de reglaj (parser vechi)'}
w('labels.tsv', ['esantion', 'tabele', 'da', 'partial', 'nu', 'procent_da'],
  [[SP.get(l['split'], l['split']), l['sample_size'], l['counts'].get('yes', 0), l['counts'].get('partly', 0), l['counts'].get('no', 0), l['yes_share']] for l in d['usability']['tier_a_labels']])
HAND = {'2026-12-08-v4-sonnet': 37, '2026-12-08-v5-sonnet': 56, '2026-12-08-v5-p12b3-sonnet': 60}   # right by hand, from docs/ACTIVITY.md
RUN = {'2026-12-08-v4-sonnet': '1 (parser v4)', '2026-12-08-v5-sonnet': '2 (parser v5)', '2026-12-08-v5-p12b3-sonnet': '3 (MCP P12b3)'}
w('question-runs.tsv', ['rulare', 'intrebari', 'corecte_de_mana', 'procent', 'apeluri_medii'],
  sorted([[RUN.get(r['run'], r['run']), r['questions'], HAND.get(r['run'], r['right_by_grader']), pct(HAND.get(r['run'], r['right_by_grader']), r['questions']), r['tool_calls_mean']] for r in d['usability']['question_runs']]))
# 10. licences
LI = {'none': 'fără licență', 'License Not Specified': 'licență nespecificată'}
w('licences.tsv', ['licenta', 'seturi'], [[LI.get(k, k), v] for k, v in sorted(d['licences']['datasets_by_licence'].items(), key=lambda x: -x[1])])
# 11. headline numbers
md = next(o for o in d['organizations']['all'] if o['organization'] == 'mdrap')
csv_total = sum(ce.values())
w('summary.tsv', ['metric', 'valoare'], [[k, v] for k, v in [
 ('seturi', S['datasets']['count']), ('resurse', S['resources']['count']), ('tabulare', S['tabular resources']['count']),
 ('descarcate', S['downloaded']['count']), ('citite', S['parsed with one table or more']['count']),
 ('seturi_descarcate', F['datasets_with_a_downloaded_resource']), ('procent_seturi_descarcate', pct(F['datasets_with_a_downloaded_resource'], S['datasets']['count'])),
 ('tabele', total), ('nivel_a', F['tier_counts']['A']), ('procent_a', st['share_of_tables']), ('nu_nivel_a', st['lost_before']),
 ('seturi_nivel_a', F['tier_a_datasets']), ('organizatii', F['organizations_in_catalog']), ('organizatii_cu_tabele', d['organizations']['with_tables']),
 ('organizatii_nivel_a', F['tier_a_organizations']), ('organizatii_20_tabele', d['organizations']['with_20_tables_or_more']),
 ('fisiere_format_gresit', fm['files_with_wrong_label']), ('procent_format_gresit', fm['wrong_label_share']),
 ('etichete_format', fm['declared_label_variants']), ('etichete_murdare', fm['resources_with_dirty_label']), ('fara_eticheta', fm['resources_without_label']),
 ('csv_total', csv_total), ('csv_non_utf8', ce.get('not utf-8 (single-byte code page, for example cp1250)', 0)),
 ('procent_csv_non_utf8', pct(ce.get('not utf-8 (single-byte code page, for example cp1250)', 0), csv_total)),
 ('seturi_vechi', fr['datasets_not_updated_for_2_years']), ('procent_seturi_vechi', fr['share']), ('prag_vechime', fr['stale_cutoff']),
 ('resurse_2016', fr['resources_by_last_modified_year'].get('2016', 0)), ('procent_resurse_2016', pct(fr['resources_by_last_modified_year'].get('2016', 0), S['resources']['count'])),
 ('mdrap_tabele', md['tables']), ('procent_mdrap', pct(md['tables'], total)), ('mdrap_procent_a', md['tier_a_share']),
 ('data_raport', d['meta']['asof'])]])
print('wrote %d CSV files to %s' % (len([f for f in os.listdir(out) if f.endswith('.csv')]), out))
if args.artifact:
    html = open(os.path.join(PAGE, 'index.html'), encoding='utf-8').read()
    start = html.index('\n', html.index('<!-- page')) + 1
    markup = html[start:html.index('<!-- /page -->')].strip('\n')
    css = open(os.path.join(PAGE, 'page.css'), encoding='utf-8').read()
    js = open(os.path.join(PAGE, 'page.js'), encoding='utf-8').read()
    page = ('<meta name="dash-one-writer">\n<meta name="dash-form" content="freeform">\n<style>\n%s</style>\n\n%s\n\n<script>\n%s</script>\n'
            % (css, markup, js))
    with open(args.artifact, 'w', encoding='utf-8') as f:
        f.write(page)
    print('wrote the artifact page to %s (%d bytes)' % (args.artifact, len(page.encode())))
