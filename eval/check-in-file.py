"""Independent check of eval/questions.json (P12b): reads the raw source files of the mirror with python-calamine and recomputes the answers.
It does not use the Parquet files or the parser. Prints one line per question: OK or DIFF. The questions with OK have checked_in_file = true.
Usage: python eval/check-in-file.py   (needs python-calamine; the mirror is at /Volumes/geana/NAS-devbox/gov2/data.gov.ro-mirror/)"""
import glob, json, re, sys
from collections import Counter
from python_calamine import CalamineWorkbook
M='/Volumes/geana/NAS-devbox/gov2/data.gov.ro-mirror/'
def f(rid): return glob.glob(M+rid+'/*')[0]
def rows(rid, sheet=0):
    wb=CalamineWorkbook.from_path(f(rid))
    return (wb.get_sheet_by_index(sheet) if isinstance(sheet,int) else wb.get_sheet_by_name(sheet)).to_python()
def hdr(rs,*words):
    for i,r in enumerate(rs):
        t=' | '.join(str(x).lower() for x in r)
        if all(w in t for w in words): return i
def ix(h,word): return next(i for i,x in enumerate(h) if word in re.sub(r'\s+',' ',str(x).lower()))
def num(x):
    if isinstance(x,(int,float)): return x
    return float(str(x).replace('.','').replace(',','.').strip())
out={}
def chk(i,got,exp):
    ok = got==exp
    print(i,'OK' if ok else 'DIFF',got if ok else (got,exp)); out[i]=ok
import os
Q={q['id']:q['expected'] for q in json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'questions.json')))}
def ev(i): return Q[i]['value'] if Q[i]['type']=='value' else Q[i].get('items') or Q[i].get('rows')
# ANOFM Feb 2026: csv, ';' separated, dot thousands
lines=open(f('0fd36a4e-202f-463d-bdb8-883ae0d94844'),encoding='utf-8-sig',errors='replace').read().splitlines()[1:]
an=[[c.strip() for c in l.split(';')] for l in lines if l.strip()]
d={r[0]:int(r[1].replace('.','')) for r in an if len(r)>1 and r[1].replace('.','').isdigit()}
print('anofm rows',len(d))
chk('q01',d['DOLJ'],ev('q01'))
chk('q16',sum(v for k,v in d.items() if not k.lower().startswith('total')),ev('q16'))
chk('q31',sorted([(k,v) for k,v in d.items() if not k.lower().startswith('total')],key=lambda x:-x[1])[:5],[tuple(r) for r in ev('q31')])
# SIRUTA
rs=rows('0ab29d86-302c-4cfa-b9b9-fd5c7ff90710'); hi=hdr(rs,'denloc'); H=[str(x).lower().strip() for x in rs[hi]]
hit=[r for r in rs[hi+1:] if 'flore' in str(r[H.index('denloc')]).lower() and str(r[H.index('jud')]).strip() in ('12','12.0') and str(r[H.index('tip')]).strip() in ('3','3.0')]
chk('q02',int(float(hit[0][H.index('siruta')])),ev('q02'))
# ETS 2023 (sheet 16)
wb=CalamineWorkbook.from_path(f('557b5e37-cfec-46f8-9d2a-51afaf1dca71')); sn=wb.sheet_names; print('ets sheets',sn[-2:])
e=wb.get_sheet_by_index(16).to_python(); hi=hdr(e,'operator'); H=e[hi]
oi,vi,si=ix(H,'operator'),ix(H,'verified'),ix(H,'sector')
chk('q04',[int(r[vi]) for r in e[hi+1:] if 'liberty galati' in str(r[oi]).lower()][0],ev('q04'))
agg=Counter()
for r in e[hi+1:]:
    if isinstance(r[vi],(int,float)) and str(r[si]).strip(): agg[re.sub(r'\s+',' ',str(r[si]).replace('\xa0',' ')).strip()]+=int(r[vi])
chk('q19',[(k,v) for k,v in agg.most_common(3)],[tuple(r) for r in ev('q19')])
# ISC dirigenti
r=rows('0abaf800-cc20-4b34-98e0-7f22d6fa3c52'); hi=hdr(r,'nume','jude'); ji=ix(r[hi],'jude')
cnt=Counter(str(x[ji]).strip() for x in r[hi+1:] if str(x[ji]).strip())
chk('q05',cnt['Cluj'],ev('q05'))
chk('q14',[k for k,v in cnt.most_common() if v>1000],ev('q14'))
# schools
r=rows('280d52b6-4c5e-489d-9b48-3dd8961f56e0'); hi=hdr(r,'judet'); H=[str(x).lower() for x in r[hi]]
ji=next(i for i,x in enumerate(H) if x.startswith('jude')); mi=[i for i,x in enumerate(H) if 'mediu' in x][-1]
print('school cols',H[ji],H[mi])
rur=[x for x in r[hi+1:] if str(x[mi]).strip().upper()=='RURAL']
chk('q08',sum(1 for x in rur if str(x[ji]).strip()=='CJ'),ev('q08'))
chk('q33',[tuple(t) for t in Counter(str(x[ji]).strip() for x in rur).most_common(3)],[tuple(t) for t in ev('q33')])
# procurement (xls)
r=rows('34251237-79c6-4af0-bfdf-a8bf30eae62a'); hi=hdr(r,'judet','cui'); H=[re.sub(r'\s+',' ',str(x).lower()).strip() for x in r[hi]]
ji,ai,vi,mi_,ti,pi=H.index('judet'),next(i for i,x in enumerate(H) if 'autoritate' in x),next(i for i,x in enumerate(H) if 'valoare estimata' in x),H.index('moneda'),next(i for i,x in enumerate(H) if x.startswith('tip contract')),next(i for i,x in enumerate(H) if x.startswith('tip procedura'))
P=[x for x in r[hi+1:] if str(x[ji]).strip()]
chk('q09',[str(x[ai]) for x in sorted([x for x in P if x[ji]=='Gorj' and x[mi_]=='RON' and num(x[vi])>20000000],key=lambda x:-num(x[vi]))],ev('q09'))
chk('q15',[tuple(t) for t in Counter(str(x[ti]) for x in P).most_common()],[tuple(t) for t in ev('q15')])
chk('q22',int(sum(num(x[vi]) for x in P if x[ji]=='Cluj' and str(x[pi]).lower()=='licitatie deschisa' and x[mi_]=='RON')),ev('q22'))
tot=Counter()
for x in P:
    if x[mi_]=='RON': tot[str(x[ai])]+=num(x[vi])
chk('q32',[(k,int(v)) for k,v in tot.most_common(5)],[tuple(r) for r in ev('q32')])
# ANL
r=rows('b0f013f3-7338-4dbc-a01b-cc07955038cc'); hi=hdr(r,'jude'); H=r[hi]; ji,li=ix(H,'jude'),ix(H,'localit'); ni=ix(H,'vinde') if any('vinde' in str(x).lower() for x in H) else len(H)-1
D=[x for x in r[hi+1:] if str(x[ji]).strip() and isinstance(x[ni],(int,float))]
chk('q10',sorted({str(x[li]).strip() for x in D if str(x[ji]).strip()=='Cluj'}),sorted(ev('q10')))
s=Counter()
for x in D: s[str(x[ji]).strip()]+=int(x[ni])
chk('q21',[tuple(t) for t in s.most_common(3)],[tuple(t) for t in ev('q21')])
# AFCN ods, sheet 0, first table (area Educatie prin Cultura)
r=rows('269e8e42-d888-45ef-a4ea-a916b14e3062',0); hi=hdr(r,'medie'); H=r[hi]; mi,oi=ix(H,'medie'),ix(H,'denumire asoc')
got=[]
for x in r[hi+1:]:
    if not str(x[0]).strip(): break
    if isinstance(x[mi],(int,float)) and x[mi]>97: got.append(str(x[oi]).strip())
chk('q11',got,ev('q11'))
# IGSU June
r=rows('12ced876-416b-49f1-a59b-6ebf22f52be8'); hi=hdr(r,'initiator'); H=r[hi]; ii,ri,pi=ix(H,'initiator'),ix(H,'risc asociat'),ix(H,'risc principal')
c=Counter(str(x[ii]) for x in r[hi+1:] if str(x[ri]).strip()=='Animale periculoase')
chk('q12',[k for k,v in c.most_common() if v>=100],ev('q12'))
chk('q17',[tuple(t) for t in Counter(str(x[pi]) for x in r[hi+1:] if str(x[pi]).strip()).most_common()],[tuple(t) for t in ev('q17')])
# MJ experts
r=rows('f41b9087-43cc-49fb-b5b0-50bc1c448b33'); hi=hdr(r,'specializ'); H=r[hi]; ji,si=ix(H,'jude'),ix(H,'specializ')
c=Counter(str(x[si]).strip() for x in r[hi+1:] if str(x[ji]).strip()=='Alba')
chk('q13',[k for k,v in c.most_common() if v>=10],ev('q13'))
c=Counter(str(x[si]).strip() for x in r[hi+1:] if str(x[ji]).strip()=='Cluj')
chk('q20',[tuple(t) for t in c.most_common(3)],[tuple(t) for t in ev('q20')])
# Bac
r=rows('89bbf8ea-3edc-4f6b-adb6-c793ddabced4'); hi=hdr(r,'mediu'); H=r[hi]; mi=ix(H,'mediu')
chk('q18',[tuple(t) for t in Counter(str(x[mi]).strip() for x in r[hi+1:] if str(x[mi]).strip()).most_common()],[tuple(t) for t in ev('q18')])
# INA
wb=CalamineWorkbook.from_path(f('4598d6dc-13c7-425c-8239-42a3dcc42424')); print('ina sheets',wb.sheet_names)
for k in range(len(wb.sheet_names)):
    r=wb.get_sheet_by_index(k).to_python()
    for x in r:
        if x and str(x[0]).strip().lower().startswith('total') and len(x)>3 and isinstance(x[1],float) and x[1]<1.01 and abs(x[1]-0.7324)<0.01: print('ina total row',k,x[:4])
# INA total share (sheet 1, second table)
r=rows('4598d6dc-13c7-425c-8239-42a3dcc42424',1)
chk('q07',[round(x[1],4) for x in r if str(x[0]).strip()=='Total' and x[1]<1][0],round(ev('q07'),4))
# ETS cement 2019-2023 (sheets 12-16)
wb=CalamineWorkbook.from_path(f('557b5e37-cfec-46f8-9d2a-51afaf1dca71')); res=[]
for k,y in zip(range(12,17),range(2019,2024)):
    e=wb.get_sheet_by_index(k).to_python(); hi=hdr(e,'operator'); H=e[hi]; vi,si=ix(H,'verified'),ix(H,'sector')
    res.append((str(y),int(sum(x[vi] for x in e[hi+1:] if str(x[si]).lower().startswith('production of cement') and isinstance(x[vi],(int,float))))))
chk('q26',res,[tuple(r) for r in ev('q26')])
# IGSU May + June counts
cnt=lambda rid:sum(1 for x in rows(rid)[hdr(rows(rid),'initiator')+1:] if str(x[0]).strip() not in ('',))
chk('q25',[('2026-05',cnt('716d1f0f-fb2f-4682-8fbb-e9701d25a705')),('2026-06',cnt('12ced876-416b-49f1-a59b-6ebf22f52be8'))],[tuple(r) for r in ev('q25')])
# Vrancea 2024 and 2025
def vr(rid):
    r=rows(rid); hi=hdr(r,'cod cpv'); return sum(1 for x in r[hi+1:] if isinstance(x[0],(int,float)))
chk('q29',[('2024-05',vr('9efeedf8-fd3c-43a8-8a69-9812e6713fe0')),('2025-05',vr('12e55041-2df8-4f45-9167-0821637a24fd'))],[tuple(r) for r in ev('q29')])
# ---- question set v2 (P12b2): the 10 answerable questions q41-q50
r=rows('3906a211-13e2-49b5-abbe-fa31e8f2fd97')                                   # Arhivele Naționale 2024: text cells with a unit
chk('q41',[int(re.sub(r'\D','',str(x[2]))) for x in r if str(x[1]).strip()=='Cereri soluționate'][0],ev('q41'))
r=rows('62c57652-ca08-40de-b5b9-4fc204d5e554'); si=ix(r[0],'sex')                 # ANITP 2025
chk('q42',[tuple(t) for t in Counter(str(x[si]).strip() for x in r[1:] if str(x[si]).strip()).most_common()],[tuple(t) for t in ev('q42')])
l=[x for x in open(f('194c66e2-a24c-4ccb-996a-614664292c80'),encoding='utf-8-sig').read().splitlines() if x.startswith('CLUJ;')][0].split(';')   # ANPIS: "126.000"
chk('q43',int(l[2].strip().replace('.','')),ev('q43'))
r=rows('17fc4c34-7437-4788-981f-0e9488eb35b0'); ji=ix(r[0],'jude')               # notari
chk('q44',sum(1 for x in r[1:] if str(x[ji]).strip().upper()=='CLUJ'),ev('q44'))
r=rows('7c89b2ec-7ba4-492e-9801-a3abb11f4f68'); ci=ix(r[0],'cej')                 # executori judecătorești
chk('q45',sum(1 for x in r[1:] if str(x[ci]).strip().upper()=='CLUJ-NAPOCA'),ev('q45'))
r=rows('d8009385-00fe-4b40-adee-9a71502c51cc')                                    # Poliția de Frontieră 2024
g=lambda w:int([x[1] for x in r if w in str(x[0])][0])
chk('q46',[('Fapte ilegale constatate',g('Fapte ilegale')),('Infracțiuni',g('Infractiuni'))],[tuple(t) for t in ev('q46')])
r=rows('76e35af9-dbe6-4ede-ae33-7c1ae555c8a4'); zi=ix(r[0],'zon')                 # sector 6, 2024
chk('q47',[tuple(t) for t in Counter(str(x[zi]).strip() for x in r[1:] if str(x[zi]).strip()).most_common(2)],[tuple(t) for t in ev('q47')])
rs=[x.rstrip('\n').split('|') for x in open(f('692030ce-83c9-4e44-b4d0-cc6aadd0b0fe'),encoding='utf-8')]   # museums, 2017-05-18
chk('q48',sum(1 for x in rs[1:] if len(x)>2 and x[2].strip()=='Cluj'),ev('q48'))
r=rows('32d7eee1-854c-4e5f-a290-ad307d993b25')                                    # CJ Cluj certificates 2024
chk('q49',sum(1 for x in r[2:] if str(x[1]).strip()),ev('q49'))                    # one row for each certificate number
r=rows('76a7b6e0-12ba-40ba-8d9c-32c0e7438a56'); ji=ix(r[0],'judetul')             # ISC laboratories: "Cluj" and "CLUJ"
chk('q50',sum(1 for x in r[1:] if str(x[ji]).strip().lower()=='cluj'),ev('q50'))
print('\nchecked in the file: %d questions, %d differ' % (len(out), sum(1 for v in out.values() if not v)))
