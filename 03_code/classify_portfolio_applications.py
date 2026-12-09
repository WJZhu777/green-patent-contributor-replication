"""Stage 3. Classify fixed parent/applications and construct firm windows and case evidence."""
from collections import Counter, defaultdict
import csv
import gzip
import hashlib
import json

import pandas as pd
from portfolio_case_documents import SECTORS, select_examples, store_table
from portfolio_paths import APPLICATIONS, CASE_COUNTS, FIRMS, KEY, NAMES, PERIODS, SCHEMES, TRACE, staged
from portfolio_taxonomies import Inventory, classifier, gtis_rules, legacy_entries

FIELDS = ("apps","known","wipo","strict","gtis","both","partial_only","vintage_unresolved",
          "supp_apps","supp_known","supp_wipo")
SEED = "industry-green-text-20261127-v1"

def digest(s):
    return hashlib.sha256(s.encode("utf8")).hexdigest()

def masked_sample(groups):
    selected = []
    assert len(groups)==6
    for (start,group),items in sorted(groups.items()):
        assert len(items)>=12
        for _,firm,app,year,pos in sorted(items)[:12]:
            selected.append((digest(f"{SEED}|mask|{firm}|{app}"),firm,app,year,start,group,len(items),pos))
    rows = [[f"T{i:02d}",*r[1:]] for i,r in enumerate(sorted(selected),1)]
    # Existing blinded judgments apply only to this exact case-to-application map.
    identity = "".join(f"{r[0]}|{r[1]}|{r[2]}\n" for r in rows)
    if digest(identity)!="1db9372e9ded0c68d5d68e24bcbb4dde9d2fc4c7cf3e921bbcac70d5b90e37d4":
        raise ValueError("Selected applications changed; frozen judgments cannot be reused")
    store_table(KEY,["case","firm","app","year","window","group","population","offset"],rows)

def build():
    names = pd.read_csv(NAMES,dtype={"firm":str}).drop_duplicates("firm").set_index("firm")
    sector_of = names.industry.to_dict()
    entries = legacy_entries()
    wipo = Inventory(entries)
    narrower = [e for e in entries if not (e["ipc_expression"]=="H10K" and "Photovoltaics" in e["topic"])]
    assert len(narrower)==len(entries)-1
    other_wipo = Inventory(narrower)
    strict, trace = classifier(*SCHEMES,with_strict_trace=True)
    gtis_match = gtis_rules()
    counts, annual, tech, pieces = (defaultdict(Counter) for _ in range(4))
    masked = defaultdict(list)
    candidates, positions = [], {}
    lock = hashlib.sha256()
    prev = None
    with gzip.open(APPLICATIONS,"rt",encoding="utf8",newline="") as src:
        for r in csv.DictReader(src):
            firm,app,year,ipc = (r[k] for k in ("firm","app","year","ipc"))
            assert prev is None or prev < (firm,app)
            prev = firm,app
            yr = int(year)
            start = 2017 if yr<2020 else 2020
            pos = int(r["offset"])
            c = counts[firm,start]
            w,known,_ = wipo.classify(ipc)
            assert known==bool(ipc)
            if r["profile"]=="0":
                c.update(supp_apps=1,supp_known=known,supp_wipo=w)
                continue
            assert r["profile"]=="1"
            s,partial,missing = strict(ipc)
            codes = ipc.split(";") if ipc else []
            g = int(any(gtis_match(k) for k in codes))
            assert max(w,s,g)<=known
            lock.update(("\t".join((firm,app,year,str(known),str(w),ipc))+"\n").encode())
            c.update(apps=1,known=known,wipo=w,strict=s,gtis=g,both=w*s,partial_only=partial,vintage_unresolved=missing)
            if w or s:
                side = "both" if w and s else "wipo_only" if w else "strict_only"
                masked[start,side].append((digest(f"{SEED}|sample|{firm}|{app}"),firm,app,yr,pos))
            sec = sector_of[firm]
            if sec not in SECTORS:
                continue
            pv = int(sec=="C39" and w and "H10K" in ipc and not other_wipo.classify(ipc)[0])
            annual[sec,yr].update(apps=1,known=known,wipo=w,strict=s,both=w*s,pv_rule_only=pv)
            tags = [("C39_requires_legacy_whole_H10K","H10K")] if pv else []
            if sec=="C26":
                tags.extend(("C26_has_"+p.rstrip("/"),p) for p in ("B01J31/","A01N") if any(k.startswith(p) for k in codes))
            for tag,prefix in tags:
                tech[tag,start].update(filings=1,gtis_any_code=g,
                    gtis_via_tagged_code=int(any(gtis_match(k) for k in codes if k.startswith(prefix))))
            if w==s:
                continue
            hits = [k for k in codes if wipo.classify(k)[0]] if w else list(trace(ipc))
            mains = tuple(sorted({k.partition("/")[0]+"/00" for k in hits}))
            assert mains
            for main in mains:
                pieces[sec,firm,main,side][start] += 1/len(mains)
            candidates.append((sec,firm,app,yr,start,side,mains,ipc))
            positions[firm,app] = pos
    records = []
    for firm,meta in names.sort_index().iterrows():
        for t in PERIODS:
            c = counts[firm,t]
            records.append((firm,meta.industry,meta.industry_name,meta.name_2016,t,t+2,*(c[k] for k in FIELDS)))
    frame = pd.DataFrame(records,columns=["firm","industry","industry_name","name_2016","start","end",*FIELDS])
    with staged(FIRMS) as dest:
        frame.to_csv(dest,index=False,encoding="utf-8-sig")
    den = frame.groupby(["industry","start"]).known.sum()
    rows = []
    for (sec,firm,main,side),c in sorted(pieces.items()):
        sign = 1 if side=="wipo_only" else -1
        gap = sign*100*(c[2020]/den[sec,2020]-c[2017]/den[sec,2017])
        rows.append((sec,firm,main,side,c[2017],c[2020],gap))
    attribution = pd.DataFrame(rows,columns=["industry","firm","ipc_main_group","side","filings0","filings1","gap_pp"])
    with staged(TRACE) as dest:
        attribution.to_csv(dest,index=False,encoding="utf-8-sig",float_format="%.13g")
    select_examples(attribution,candidates,entries,trace,positions)
    masked_sample(masked)
    meta = dict(annual_cases={s:[dict(year=y,**annual[s,y]) for y in range(2017,2023)] for s in SECTORS},
                case_filings={tag:{t:tech[tag,t] for t in PERIODS} for tag in sorted({k for k,_ in tech})},
                sorted_ipc_rows_sha256=lock.hexdigest())
    with staged(CASE_COUNTS) as dest:
        dest.write_text(json.dumps(meta,indent=2)+"\n",encoding="utf8")
    print(f"{len(frame)} firm windows, {sum(frame.apps)} primary applications, {sum(frame.supp_apps)} supplemental")

if __name__=="__main__":
    build()
