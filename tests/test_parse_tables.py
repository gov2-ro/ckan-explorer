"""Tests for parse-tables.py (no network). Run: python3 -m unittest discover tests
Tests that need duckdb or python-calamine skip when the module is missing."""
import importlib.util
import json
import os
import shutil
import tempfile
import unittest
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("pt", os.path.join(HERE, "..", "parse-tables.py"))
pt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pt)

try:
    import duckdb  # noqa: F401
except ImportError:
    duckdb = None
try:
    import python_calamine  # noqa: F401
except ImportError:
    python_calamine = None


def mini_xlsx(path, rows):
    """A minimal XLSX with one sheet; text cells are inline strings."""
    def cell(r, c, v):
        ref = '%s%d' % (chr(65 + c), r + 1)
        if isinstance(v, (int, float)):
            return '<c r="%s"><v>%s</v></c>' % (ref, v)
        return '<c r="%s" t="inlineStr"><is><t>%s</t></is></c>' % (ref, v)
    body = ''.join('<row r="%d">%s</row>' % (r + 1, ''.join(cell(r, c, v) for c, v in enumerate(row) if v is not None))
                   for r, row in enumerate(rows))
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('[Content_Types].xml', '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="xml" ContentType="application/xml"/><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                   '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>')
        z.writestr('_rels/.rels', '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" '
                   'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr('xl/workbook.xml', '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                   'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="S1" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels', '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" '
                   'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr('xl/worksheets/sheet1.xml', '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>%s</sheetData></worksheet>' % body)


def data_rows(n, start=1):
    return [['Alba', 10 * i, 5 + i, 'x%d' % i] for i in range(start, start + n)]


HDR = ['Judet', 'Populatie', 'Suprafata', 'Cod']


class TestParseTables(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_sniff_xlsx_named_xls(self):
        p = os.path.join(self.tmp, 'data.xls')
        mini_xlsx(p, [HDR] + data_rows(3))
        self.assertEqual(pt.sniff(p), 'xlsx')
        q = os.path.join(self.tmp, 'doc.ods')
        with zipfile.ZipFile(q, 'w') as z:
            z.writestr('word/document.xml', '<x/>')
        self.assertEqual(pt.sniff(q), 'docx')
        r = os.path.join(self.tmp, 'a.xlsx')
        with open(r, 'wb') as fh:
            fh.write(b'%PDF-1.4 ...')
        self.assertEqual(pt.sniff(r), 'pdf')
        if python_calamine:
            rows = pt.read_xl(p)[0][1]
            self.assertEqual(pt.extract_tables(rows)[0]['sources'], HDR)

    @unittest.skipUnless(duckdb, 'duckdb missing')
    def test_csv_cp1250_semicolon(self):
        p = os.path.join(self.tmp, 'f.csv')
        txt = 'Judeţ;Populaţia;Suprafaţa\nAlba;100;5,5\nArad;200;6,5\nBraşov;300;7,5\n'
        open(p, 'wb').write(txt.encode('cp1250'))
        rows, info = pt.read_csv_rows(p, self.tmp)
        self.assertEqual(info['encoding'], 'cp1250')
        t = pt.extract_tables(rows)[0]
        self.assertEqual(t['sources'], ['Judeţ', 'Populaţia', 'Suprafaţa'])
        self.assertEqual(t['names'], ['judet', 'populatia', 'suprafata'])
        self.assertEqual(t['nrows'], 3)

    @unittest.skipUnless(duckdb, 'duckdb missing')
    def test_csv_rows_not_dropped(self):
        # DuckDB (ignore_errors) skips this row: a field that starts with a quote and goes on with text, and a non-ASCII letter
        bad = '"Ioan Raica" City Museum - SEBE\u0218|515800'
        lines = ['nume|cod'] + ['v%d_0|v%d_1' % (r, r) for r in range(5)] + [bad] + ['w%d_0|w%d_1' % (r, r) for r in range(5)]
        p = os.path.join(self.tmp, 'q.csv')
        open(p, 'w', encoding='utf-8', newline='').write('\n'.join(lines) + '\n')
        rows, info = pt.read_csv_rows(p, self.tmp)
        self.assertEqual(len(rows), 12)
        self.assertEqual(info['recovered'], 1)
        self.assertEqual(info['reader'], 'python')
        self.assertIn('515800', [r[1] for r in rows])      # the skipped row is there

    @unittest.skipUnless(duckdb, 'duckdb missing')
    def test_csv_caret_delimiter_fallback(self):
        p = os.path.join(self.tmp, 'f.csv')
        lines = ['Nume^Adresa, strada^Cod'] + ['Ion %d^Str. A, nr. %d^C%d' % (i, i, i) for i in range(6)]
        open(p, 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
        rows, info = pt.read_csv_rows(p, self.tmp)
        t = pt.extract_tables(rows)[0]
        self.assertEqual(t['ncols'], 3)
        self.assertEqual(t['sources'][1], 'Adresa, strada')
        self.assertEqual(t['nrows'], 6)

    def test_title_rows_skipped_header_found(self):
        rows = [['Raport anual 2020'], ['Sursa: Ministerul'], [], HDR] + data_rows(4)
        (t,) = pt.extract_tables(rows)
        self.assertEqual((t['header_first'], t['header_last'], t['first_data_row']), (3, 3, 4))
        self.assertIn('title_rows', t['issues'])
        self.assertIn('Raport anual 2020', t['notes'])
        self.assertEqual(t['nrows'], 4)

    def test_two_row_header_joined(self):
        rows = [['Judet', 'Populatie', None, 'Cod'], [None, 'urban', 'rural', None]] + [['Alba', 10 * i, 5 + i, 'x%d' % i] for i in range(1, 5)]
        (t,) = pt.extract_tables(rows)
        self.assertIn('multi_row_header', t['issues'])
        self.assertEqual((t['header_first'], t['header_last']), (0, 1))
        self.assertEqual(t['sources'], ['Judet', 'Populatie / urban', 'Populatie / rural', 'Cod'])
        merged = pt.header_texts(rows, 0, 1, 4, [((0, 1), (0, 2))])
        self.assertEqual(merged, ['Judet', 'Populatie / urban', 'Populatie / rural', 'Cod'])

    def test_two_tables_in_one_sheet(self):
        rows = [HDR] + data_rows(4) + [[], [], ['Alt tabel', 'Valoare', 'Unitate']] + [['A%d' % i, i, 'kg'] for i in range(4)]
        ts = pt.extract_tables(rows)
        self.assertEqual(len(ts), 2)
        self.assertEqual(ts[0]['sources'], HDR)
        self.assertEqual(ts[1]['sources'], ['Alt tabel', 'Valoare', 'Unitate'])
        self.assertEqual((ts[0]['nrows'], ts[1]['nrows']), (4, 4))

    def test_totals_row_flagged_not_dropped(self):
        rows = [HDR] + data_rows(4) + [['Total', 100, 50, None]] + [['Nota: date provizorii', None, None, None]]
        (t,) = pt.extract_tables(rows)
        self.assertIn('totals_row', t['issues'])
        self.assertIn('notes_below', t['issues'])
        self.assertEqual(t['nrows'], 5)
        self.assertEqual(t['cols'][0][-1], 'Total')
        self.assertIn('date provizorii', t['notes'])

    def test_float_and_duplicate_names(self):
        rows = [['Judet', 2008.0, 2009.0, 'Valoare', 'Valoare', None, 'order', 'A', 'B', 'C', 'D']] + \
               [['Alba', 1, 2, 3, 4, 5, 6, 7, 8, 9, 10] for _ in range(4)]
        (t,) = pt.extract_tables(rows)
        self.assertEqual(t['sources'][1:3], ['2008', '2009'])
        self.assertEqual(t['names'], ['judet', 'c_2008', 'c_2009', 'valoare', 'valoare_2', 'col_6', 'order_', 'a', 'b', 'c', 'd'])
        self.assertIn('float_header_names', t['issues'])

    def test_anpm_no_readings_is_no_table(self):
        p = os.path.join(self.tmp, 'file')
        open(p, 'w').write('<?xml version="1.0"?><root xmlns="http://nepa.anpm.ro/air-quality"><station code="A" description="d">'
                           '<parameter name="SO2" formula="SO2"/></station></root>')
        rec, tabs, dp = pt.process_resource(None, self.tmp, self.tmp, 'rid', p, {}, {})
        self.assertEqual((rec['status'], rec['error'], tabs), ('no_table', 'no_readings', []))

    @unittest.skipUnless(duckdb, 'duckdb missing')
    def test_anpm_readings_view(self):
        files = os.path.join(self.tmp, 'files', 'r1'); os.makedirs(files)
        open(os.path.join(files, 'file'), 'w').write(
            '<?xml version="1.0"?><root xmlns="http://nepa.anpm.ro/air-quality"><station code="A" description="d">'
            '<parameter name="SO2" formula="SO2"><measurement date="2007-01-01T00:00:00" value="1.5" validated="1" certified="0" version="1"/>'
            '</parameter></station></root>')
        cat = os.path.join(self.tmp, 'cat.jsonl'); open(cat, 'w').write('')
        out = os.path.join(self.tmp, 'out')
        pt.run(os.path.join(self.tmp, 'files'), cat, out)
        con = duckdb.connect(os.path.join(out, 'catalog.duckdb'), read_only=True)
        self.assertEqual(con.execute('select resource_id, value from anpm_air_quality').fetchall(), [('r1', 1.5)])

    @unittest.skipUnless(duckdb, 'duckdb missing')
    def test_incremental_skips_same_sha256(self):
        files = os.path.join(self.tmp, 'files')
        d = os.path.join(files, 'r1'); os.makedirs(d)
        open(os.path.join(d, 'file'), 'w').write('Judet,Populatie,Suprafata\n' + ''.join('Alba,%d,%d.5\n' % (i, i) for i in range(6)))
        cat = os.path.join(self.tmp, 'cat.jsonl')
        open(cat, 'w').write(json.dumps(dict(id='p1', organization=dict(name='org'), resources=[dict(id='r1', format='CSV')])) + '\n')
        out = os.path.join(self.tmp, 'out')
        s1 = pt.run(files, cat, out)
        self.assertEqual(s1.get('ok'), 1)
        con = duckdb.connect(os.path.join(out, 'catalog.duckdb'), read_only=True)
        self.assertEqual(con.execute('select package_id, organization, status from resources').fetchall(), [('p1', 'org', 'ok')])
        self.assertEqual(con.execute('select name, type from columns order by position').fetchall(),
                         [('judet', 'VARCHAR'), ('populatie', 'BIGINT'), ('suprafata', 'DOUBLE')])
        con.close()
        s2 = pt.run(files, cat, out)
        self.assertEqual((s2.get('unchanged'), s2.get('ok')), (1, None))
        open(os.path.join(d, 'file'), 'a').write('Arad,9,9.5\n')
        s3 = pt.run(files, cat, out)
        self.assertEqual(s3.get('ok'), 1)

    # ------------------------------------------------------------ round 2
    def test_section_row_not_joined_to_header(self):
        rows = [['articol', 'suma', 'data'], ['cheltuieli de personal'], ['salarii', 100, '2025-01-01'], ['sporuri', 200, '2025-01-02'],
                ['bunuri si servicii'], ['utilitati', 300, '2025-01-03'], ['chirii', 400, '2025-01-04']]
        (t,) = pt.extract_tables(rows)
        self.assertEqual(t['sources'], ['articol', 'suma', 'data', 'section'])
        self.assertEqual(t['nrows'], 4)
        self.assertEqual(t['cols'][3], ['cheltuieli de personal'] * 2 + ['bunuri si servicii'] * 2)
        self.assertIn('section_rows', t['issues'])
        self.assertNotIn('multi_row_header', t['issues'])

    def test_code_row_dropped(self):
        rows = [['Judet', 'Populatie', 'Suprafata', 'Total'], ['c0', 'c1', 'c2', 'c4=c2+c3']] + data_rows(4)
        (t,) = pt.extract_tables(rows)
        self.assertEqual(t['sources'], HDR[:3] + ['Total'])
        self.assertEqual(t['nrows'], 4)
        self.assertEqual(t['codes'], ['c0', 'c1', 'c2', 'c4=c2+c3'])
        self.assertIn('code_row', t['issues'])
        rows = [HDR, [1, 2, 3, 4]] + data_rows(4)
        self.assertEqual(pt.extract_tables(rows)[0]['codes'], ['1', '2', '3', '4'])

    def test_year_header_row_found(self):
        rows = [['Titlu'], [], ['Datoria', 2019, 2020.0, 2021.0, '2022'], [], ['total', 1.5, 2.5, 3.5, 4.5], ['pib', 0.1, 0.2, 0.3, 0.4],
                ['alta', 5.5, 6.5, 7.5, 8.5]]
        (t,) = pt.extract_tables(rows)
        self.assertEqual(t['sources'], ['Datoria', '2019', '2020', '2021', '2022'])
        self.assertEqual(t['nrows'], 3)

    @unittest.skipUnless(duckdb, 'duckdb missing')
    def test_csv_sniff_failure_falls_back(self):
        p = os.path.join(self.tmp, 'f.csv')
        # ragged rows, a quote inside a field, a one-column preface: the DuckDB sniffer cannot find a dialect
        lines = ['Raport "special', 'a;b;c', 'x;"y;1', 'Judet;Populatie;Suprafata'] + ['Alba;%d;%d,5' % (i, i) for i in range(6)] + ['Arad;1;2;3;4;5']
        open(p, 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
        rows, info = pt.read_csv_rows(p, self.tmp)
        self.assertGreaterEqual(len(rows), 10)
        self.assertEqual(info['delimiter'], ';')
        import unittest.mock as mock
        p2 = os.path.join(self.tmp, 'g.csv')
        open(p2, 'w', encoding='utf-8').write('A;B\n1;2\n3;4\n')

        class Boom:
            def __getattr__(self, n):
                raise duckdb.Error('boom')
            def close(self):
                pass
        with mock.patch.object(duckdb, 'connect', lambda *a, **k: Boom()):
            rows, info = pt.read_csv_rows(p2, self.tmp)
        self.assertEqual((rows, info['reader']), ([['A', 'B'], ['1', '2'], ['3', '4']], 'python'))

    def test_blank_header_fill_only_over_data(self):
        rows = [['Judet', 'Populatie', None, None, 'Cod'], [None, 'urban', 'rural', None, None]] + \
               [['Alba', 10 * i, 5 + i, None, 'x%d' % i] for i in range(1, 5)]
        merges = [((0, 1), (0, 3))]
        hd = pt.header_texts(rows, 0, 1, 5, merges, [True, True, True, False, True])
        self.assertEqual(hd, ['Judet', 'Populatie / urban', 'Populatie / rural', '', 'Cod'])
        (t,) = pt.extract_tables(rows, merges)
        self.assertEqual(len(t['sources']), 4)
        self.assertEqual(len(set(t['names'])), 4)

    def test_title_row_with_two_cells_not_header(self):
        rows = [['anexa 3/13/01', 'mii lei'], ['Judet', 'Populatie', 'Suprafata', 'Cod']] + data_rows(4)
        (t,) = pt.extract_tables(rows)
        self.assertEqual(t['sources'], HDR)
        self.assertEqual(t['header_first'], 1)

    def test_headerless_block_stored(self):
        rows = [HDR] + data_rows(4) + [[]] + [['Beta', 5 * i, 'y%d' % i] for i in range(1, 8)]
        ts = pt.extract_tables(rows)
        self.assertEqual(len(ts), 2)
        self.assertIsNone(ts[1]['header_first'])
        self.assertIn('no_header', ts[1]['issues'])
        self.assertLessEqual(ts[1]['confidence'], 0.3)
        self.assertEqual(ts[1]['names'], ['col_1', 'col_2', 'col_3'])
        self.assertEqual(ts[1]['nrows'], 7)

    def test_romanian_numbers_typed(self):
        t, fmt, cells, amb = pt.typed_column(['1.234,56', '12,5', ' 7 ', '1.000.000,5', None])
        self.assertEqual((t, fmt, amb), ('DOUBLE', 'ro_decimal', False))
        self.assertEqual(cells[:4], [1234.56, 12.5, 7.0, 1000000.5])
        t, fmt, cells, _ = pt.typed_column(['12,5%', '3%', '40,25%'])
        self.assertEqual((t, fmt, cells), ('DOUBLE', 'ro_percent', [12.5, 3.0, 40.25]))
        t, fmt, cells, _ = pt.typed_column(['12,5', 'abc', 'def', 'ghi'] + ['1,5'] * 4)
        self.assertEqual((t, fmt), ('VARCHAR', ''))   # under 95% parse: text
        self.assertEqual(pt.typed_column(['0123', '12,5'])[0], 'VARCHAR')

    @unittest.skipUnless(duckdb, 'duckdb missing')
    def test_dot_thousands_not_decimal(self):
        files = os.path.join(self.tmp, 'files')
        d = os.path.join(files, 'r1'); os.makedirs(d)
        lines = ['Judet ; Numar total someri ; Femei ; Rata ; Rata femei'] + \
                ['ALBA ; 6.130 ; 3.013 ; 4,03 ; 4,48', 'ARAD ; 5.210 ; 2.100 ; 3,10 ; 3,50', 'ARGES ; 9.999 ; 4.444 ; 5,00 ; 5,50']
        open(os.path.join(d, 'rata.csv'), 'w').write('\n'.join(lines) + '\n')
        d2 = os.path.join(files, 'r2'); os.makedirs(d2)   # no comma decimals: 6.130 is ambiguous, stays text
        open(os.path.join(d2, 'f.csv'), 'w').write('Judet,Numar,Alt\nALBA,6.130,1.5\nARAD,5.210,2.5\nARGES,9.999,3.5\n')
        cat = os.path.join(self.tmp, 'cat.jsonl'); open(cat, 'w').write('')
        out = os.path.join(self.tmp, 'out')
        pt.run(files, cat, out)
        con = duckdb.connect(os.path.join(out, 'catalog.duckdb'), read_only=True)
        got = con.execute("select name, type, format from columns where table_id='r1/0/0' order by position").fetchall()
        self.assertEqual(got[1:], [('numar_total_someri', 'BIGINT', 'ro_thousands'), ('femei', 'BIGINT', 'ro_thousands'),
                                   ('rata', 'DOUBLE', 'ro_decimal'), ('rata_femei', 'DOUBLE', 'ro_decimal')])
        pq = os.path.join(out, con.execute("select parquet_path from tables where table_id='r1/0/0'").fetchone()[0])
        self.assertEqual(con.execute("select numar_total_someri, rata from read_parquet('%s') where trim(judet)='ALBA'" % pq).fetchall(), [(6130, 4.03)])
        got = con.execute("select name, type from columns where table_id='r2/0/0' order by position").fetchall()
        self.assertEqual(got[1], ('numar', 'VARCHAR'))
        self.assertEqual(got[2], ('alt', 'DOUBLE'))
        self.assertIn('ambiguous_number', con.execute("select issues from tables where table_id='r2/0/0'").fetchone()[0])
        t, _, _, amb = pt.typed_column(['1.234.567', '6.130'])
        self.assertEqual((t, amb), ('BIGINT', False))

    # ---- round 3 (v3)
    @unittest.skipUnless(duckdb, 'duckdb missing')
    def test_total_column_marks_totals_rows(self):
        files = os.path.join(self.tmp, 'files')
        d = os.path.join(files, 'r1'); os.makedirs(d)
        lines = ['Judet,Someri,Femei', 'TOTAL:,60,30', 'Alba,10,5', 'Total general,50,25', 'Arad,20,10', 'Bihor,30,15', 'Total,60,30']
        open(os.path.join(d, 'f.csv'), 'w').write('\n'.join(lines) + '\n')
        d2 = os.path.join(files, 'r2'); os.makedirs(d2)   # last row found by the totals rule only
        open(os.path.join(d2, 'f.csv'), 'w').write('Judet,Someri\nAlba,10\nArad,20\nBihor,30\nSuma judete,60\n')
        cat = os.path.join(self.tmp, 'cat.jsonl'); open(cat, 'w').write('')
        out = os.path.join(self.tmp, 'out')
        pt.run(files, cat, out)
        con = duckdb.connect(os.path.join(out, 'catalog.duckdb'), read_only=True)
        pq = os.path.join(out, con.execute("select parquet_path from tables where table_id='r1/0/0'").fetchone()[0])
        self.assertEqual(con.execute("select trim(judet), _total from read_parquet('%s')" % pq).fetchall(),
                         [('TOTAL:', True), ('Alba', False), ('Total general', True), ('Arad', False), ('Bihor', False), ('Total', True)])
        self.assertEqual(con.execute("select total_rows, data_rows from tables where table_id='r1/0/0'").fetchone(), (3, 6))
        pq = os.path.join(out, con.execute("select parquet_path from tables where table_id='r2/0/0'").fetchone()[0])
        self.assertEqual([r[0] for r in con.execute("select _total from read_parquet('%s')" % pq).fetchall()], [False, False, False, True])
        self.assertEqual(pt.plain('TOTĂ:'), 'tota')
        self.assertTrue(pt.is_total_row([None, 'TOTAL GENERAL', 5]))
        self.assertFalse(pt.is_total_row(['Totalitate', 5]))

    def test_vertical_merge_filled_down(self):
        rows = [['Categorie', 'Subcategorie']] + [['A', 's1'], [None, 's2'], [None, 's3'], ['B', 's4'], [None, 's5'], ['C', 's6']]
        merges = [((1, 0), (3, 0)), ((4, 0), (5, 0)), ((0, 0), (0, 1))]   # the last range is in the header: no fill
        (t,) = pt.extract_tables(rows, merges)
        self.assertEqual(t['cols'][0], ['A', 'A', 'A', 'B', 'B', 'C'])
        self.assertIn('merged_cells_filled', t['issues'])
        (t2,) = pt.extract_tables(rows, [])
        self.assertEqual(t2['cols'][0][1], 'A')           # v5: no merged range, but the same rows fill down by the implicit rule
        self.assertNotIn('merged_cells_filled', t2['issues'])
        self.assertIn('implicit_fill_down', t2['issues'])

    def test_code_row_header_uses_row_above(self):
        codes = ['C0', 'C1', 'C2', 'C3', 'C4=C2+C3']
        body = [[str(i), 'Alba', 10 + i, 20 + i, 30 + 2 * i] for i in range(1, 7)]
        # the header block, a blank row, then the code row and the data
        rows = [['SITUATIE'], [], ['Nr. crt', 'Specialitate', 'Medici', None, None], [None, None, 'Spec.', 'Primari', 'TOTAL'], []] + [codes] + body
        (t,) = pt.extract_tables(rows)
        self.assertEqual((t['header_first'], t['header_last']), (2, 3))
        self.assertEqual(t['sources'], ['Nr. crt', 'Specialitate', 'Medici / Spec.', 'Medici / Primari', 'Medici / TOTAL'])
        self.assertEqual(t['codes'], codes)
        self.assertEqual(t['nrows'], 6)
        self.assertGreaterEqual(t['confidence'], 0.7)
        # a header row, a code row, the data (the header was not found before when it had few cells)
        rows = [['Nr', 'Judet', 'Suma', 'Din care'], codes[:4]] + [r[:4] for r in body[:3]]
        (t,) = pt.extract_tables(rows)
        self.assertEqual(t['sources'], ['Nr', 'Judet', 'Suma', 'Din care'])
        self.assertEqual(t['codes'], codes[:4])
        # no header-like row above: the table stays, with a confidence of 0.5 or less
        rows = [codes] + body
        (t,) = pt.extract_tables(rows)
        self.assertIn('code_row_header', t['issues'])
        self.assertLessEqual(t['confidence'], 0.5)
        self.assertEqual(t['nrows'], 6)

    def test_letter_header_is_code_row(self):
        W = 3
        self.assertTrue(pt.is_code_header(['A', 'B', 'C'], W))
        self.assertTrue(pt.is_code_header(['A', 'B'], 2))
        self.assertFalse(pt.is_code_header(['M', 'F', 'A'], W))      # not in order
        self.assertFalse(pt.is_code_header(['Judet', 'Suma', 'Total'], W))
        rows = [['Codificare pentru natura tranzactiei'], [], ['A', 'B']] + [['%d. Categorie' % i, '%d. Descriere lunga a tranzactiei' % i] for i in range(1, 8)]
        (t,) = pt.extract_tables(rows)
        self.assertIn('code_row_header', t['issues'])
        self.assertLessEqual(t['confidence'], 0.5)
        self.assertEqual(t['nrows'], 7)

    def test_sparse_wide_columns_to_notes(self):
        W = 60
        hdr = ['Col%d' % i for i in range(3)] + [None] * (W - 3)
        rows = [hdr]
        for i in range(6):
            r = ['x%d' % i, 10 + i, 20 + i] + [None] * (W - 3)
            rows.append(r)
        rows[3][10] = 'stray'; rows[1][40] = 'other'
        rows[2][50] = 'two'; rows[4][50] = 'values'   # two values: the column stays
        (t,) = pt.extract_tables(rows)
        self.assertEqual(t['ncols'], 4)
        self.assertIn('11: stray', t['notes'])
        self.assertIn('41: other', t['notes'])
        self.assertIn('sparse_columns_dropped', t['issues'])
        self.assertEqual(t['nrows'], 6)

    def test_file_number_format_comma_thousands(self):
        # a file with dot decimals (3.53) reads ' 5,421 ' as 5421; a file without them keeps the text
        cells = [' 5,421     ', ' 3,162 ', ' 956 ', ' 8,479 ']
        self.assertTrue(pt.file_en([[['A', ' 3.53 '], ['B', '1.64']]]))
        self.assertFalse(pt.file_en([[['A', ' 3.53 '], ['B', '1,64']]]))     # comma decimal: Romanian
        self.assertFalse(pt.file_en([[['A', '1.234'], ['B', '2.345']]]))       # 3 digits after the dot: not a decimal
        typ, fmt, out, amb = pt.typed_column(cells, False, True)
        self.assertEqual((typ, out[0], out[2]), ('BIGINT', 5421.0, 956.0))
        self.assertEqual(pt.typed_column(cells, False, False)[0], 'VARCHAR')
        rows = [['JUDET', 'Total', 'Rata'], ['ALBA', ' 5,421 ', ' 3.53 '], ['ARAD', ' 3,162 ', ' 1.64 '], ['BIHOR', ' 956 ', ' 2.25 '],
                ['BRAILA', ' 5,154 ', ' 4.78 '], ['CLUJ', ' 4,000 ', ' 2.10 ']]
        (t,) = pt.extract_tables(rows)
        tc = [pt.typed_column(c, False, pt.file_en([rows])) for c in t['cols']]
        self.assertEqual([x[0] for x in tc], ['VARCHAR', 'BIGINT', 'DOUBLE'])

    def test_merged_super_header_not_long_text(self):
        sup = 'Numarul pacientilor cu diagnostic de cancer ovarian care au beneficiat de panelul de teste genetice in anul de referinta'
        rows = [['Judet', sup, None, 'Observatii'], [None, 'Panel 1', 'Panel 2', None]] + [['J%d' % i, 10 + i, 20 + i, 30 + i] for i in range(8)]
        merges = [((0, 1), (0, 2))]
        (t,) = pt.extract_tables(rows, merges)
        self.assertEqual((t['header_first'], t['header_last']), (0, 1))
        self.assertNotIn('long_header_text', t['reasons'])
        self.assertGreaterEqual(t['confidence'], 0.6)

    # ---- round 4 (v5)
    def test_subtotal_row_starting_with_total(self):
        for txt in ('TOTAL CHELTUIELI', 'Total județ', 'Total: Alba', 'total'):
            self.assertTrue(pt.is_total_row([txt, 5]), txt)
        self.assertFalse(pt.is_total_row(['Totalizator', 5]))
        self.assertFalse(pt.is_total_row(['Subtotal', 5]))
        rows = [HDR] + data_rows(3) + [['TOTAL CHELTUIELI CURENTE', 60, 30, None]] + data_rows(2, 5)
        (t,) = pt.extract_tables(rows)
        self.assertEqual(t['total'], [False, False, False, True, False, False])

    def test_last_row_without_label_that_sums_is_total(self):
        rows = [HDR] + [['Alba', 10, 5, 'x'], ['Arad', 20, 6, 'y'], ['Bihor', 30, 7, 'z'], ['Cluj', 40, 8, 'w'], [None, 100, 26, None]]
        (t,) = pt.extract_tables(rows)
        self.assertEqual(t['total'], [False, False, False, False, True])
        rows[-1] = [None, 99, 25, None]                      # the numbers do not add up: a data row
        (t,) = pt.extract_tables(rows)
        self.assertEqual(sum(t['total']), 0)

    def test_number_patterns_space_dash_unit(self):
        typ, fmt, out, amb = pt.typed_column(['30 537.50', '1\u00a0200.25', '-', '47063.76', '\u2014'])
        self.assertEqual((typ, out), ('DOUBLE', [30537.5, 1200.25, None, 47063.76, None]))
        typ, fmt, out, amb = pt.typed_column(['1500 lei', '2 500 lei', '-', '30'])
        self.assertEqual((typ, out), ('BIGINT', [1500.0, 2500.0, None, 30.0]))
        self.assertEqual(pt.typed_column(['5.5', 12.0, '-'])[0], 'DOUBLE')           # a number cell and a dash
        typ, fmt, out, amb = pt.typed_column(['-', '-', '\u2013'])                  # dashes only: empty, not text
        self.assertEqual(out, [None, None, None])
        self.assertEqual(pt.typed_column(['x', 'x', 'x'])[2], ['x', 'x', 'x'])      # marks are data
        self.assertEqual(pt.typed_column(['Alba', '-', '12'])[0], 'VARCHAR')         # a word keeps the text
        self.assertEqual(pt.typed_column(['007', '-', '012'])[0], 'VARCHAR')         # leading zeros: a code
        self.assertEqual(pt.typed_column(['1.234,50', '-', '2,5'])[0], 'DOUBLE')      # Romanian reader unchanged
        typ, fmt, out, amb = pt.typed_column(['219,981.30', '107829.00', '1.656.603,96', '700000,00'])    # a column with several formats
        self.assertEqual((typ, out), ('DOUBLE', [219981.3, 107829.0, 1656603.96, 700000.0]))
        self.assertEqual(pt.typed_column(['1.436e-06', 'IE', '0.5'])[0], 'DOUBLE')    # scientific notation, notation key
        self.assertEqual(pt.typed_column(['1,234', '5', '7'])[0], 'VARCHAR')           # ambiguous: stays text
        self.assertEqual(pt.typed_column(['7999,99.60', '5.5'])[0], 'VARCHAR')         # a cell that does not parse keeps the text

    def test_implicit_fill_down_category_column(self):
        rows = [['Categorie', 'Sub', 'Valoare']] + [['A', 's1', 1], [None, 's2', 2], [None, 's3', 3], ['B', 's4', 4], [None, 's5', 5],
                                                    ['Total', None, 15]]
        (t,) = pt.extract_tables(rows)
        self.assertEqual(t['cols'][0], ['A', 'A', 'A', 'B', 'B', 'Total'])
        self.assertIn('implicit_fill_down', t['issues'])
        # a totals row with a blank first cell is not filled
        rows = [['Categorie', 'Sub', 'Valoare']] + [['A', 's1', 1], [None, 's2', 2], ['B', 's3', 3], [None, 'Total judet', 9]]
        (t,) = pt.extract_tables(rows)
        self.assertEqual(t['cols'][0], ['A', 'A', 'B', None])
        # no fill: a value without blanks below it (two single rows), numbers in the column, a first row without a value
        for first in (['A', 'B', 'C', 'D', None, 'E'], [1, None, 2, None, 3, None], [None, 'A', None, 'B', None, 'C']):
            rows = [['Categorie', 'Sub', 'Valoare']] + [[v, 's%d' % i, i] for i, v in enumerate(first)]
            (t,) = pt.extract_tables(rows)
            self.assertNotIn('implicit_fill_down', t['issues'], first)
        # blank rows without data in the other columns: no fill
        rows = [['Categorie', 'Sub', 'Valoare']] + [['A', 's1', 1], [None, None, None], ['B', 's2', 2], [None, None, None]]
        self.assertNotIn('implicit_fill_down', pt.extract_tables(rows)[0]['issues'])

    def test_text_cells_trimmed(self):
        typ, fmt, out, amb = pt.typed_column(['Alba ', '\u00a0DOLJ', '\tArad\u00a0', 'Cluj Napoca', None, '  '])
        self.assertEqual(typ, 'VARCHAR')
        self.assertEqual(out[:4], ['Alba', 'DOLJ', 'Arad', 'Cluj Napoca'])      # the inner space stays
        self.assertTrue(pt.empty(out[5]))
        rows = [HDR] + [['Alba ', 1, 2, 'x'], ['\u00a0DOLJ', 3, 4, 'y'], ['Arad', 5, 6, 'z'], ['Cluj', 7, 8, 'w']]
        (t,) = pt.extract_tables(rows)
        self.assertEqual(pt.typed_column(t['cols'][0])[2], ['Alba', 'DOLJ', 'Arad', 'Cluj'])
        before = pt.STATS['trimmed_cells']
        pt.typed_column(['a ', 'b'])
        self.assertEqual(pt.STATS['trimmed_cells'], before + 1)


if __name__ == '__main__':
    unittest.main()
