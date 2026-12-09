"""Trace the largest two IPC main-group differences per case industry to original applications."""
import csv
import hashlib
import json
import re
from portfolio_paths import PATENTS, EXAMPLES, staged
from portfolio_taxonomies import Inventory

SECTORS = ("C26","C39")

def store_table(path,header,rows):
    import io
    stream = io.StringIO(newline="")
    writer = csv.writer(stream,lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    data = stream.getvalue().encode("utf-8-sig")
    if path.exists() and path.read_bytes()==data:
        return
    with staged(path) as dest:
        dest.write_bytes(data)

def doc_at(stream,offset,app):
    stream.seek(offset)
    row=next(csv.reader(line.decode("utf8") for line in iter(stream.readline,b"")))
    assert app==re.sub("[^0-9A-Z]","",row[8].upper()).removeprefix("CN")
    return row

def select_examples(out,applications,entries,trace,positions):
    single_entry=[(entry,Inventory([entry])) for entry in entries]
    selected=[]
    for sec in SECTORS:
        x=out[out.industry.eq(sec)]
        tech=x.groupby("ipc_main_group").gap_pp.sum()
        for group in tech.abs().sort_values(ascending=False,kind="stable").head(2).index:
            sub=x[x.ipc_main_group.eq(group)]
            side=sub.groupby("side").gap_pp.sum().abs().idxmax()
            lead=sub[sub.side.eq(side)].set_index("firm").gap_pp.abs().idxmax()
            pool=[v for v in applications if v[0]==sec and v[5]==side and group in v[6]]
            for window in (2017,2020):
                sample=[v for v in pool if v[4]==window]
                if not sample:
                    continue
                def order(v):
                    return hashlib.sha256(f"reversal-text-v1|{group}|{v[1]}|{v[2]}".encode()).digest()
                sample.sort(key=order)
                first=next((v for v in sample if v[1]==lead),sample[0])
                rest=[v for v in sample if v[2]!=first[2]]
                other=next((v for v in rest if v[1]!=first[1]),rest[0] if rest else None)
                for v in [first]+([other] if other is not None else []):
                    sector,firm,app,year,start,_,groups,ipc=v
                    if side=="wipo_only":
                        hits=sorted({(c,e["ipc_expression"]) for c in ipc.split(";") if c.split("/")[0]+"/00"==group
                                     for e,inv in single_entry if inv.classify(c)[0]})
                    else:
                        hits=sorted((c,rule) for c,rules in trace(ipc).items()
                                    if c.split("/")[0]+"/00"==group for rule in rules)
                    assert hits
                    selected.append((sector,group,side,lead,firm,app,year,start,len(groups),json.dumps(hits,ensure_ascii=False)))
    rows=[]
    csv.field_size_limit(100_000_000)
    with PATENTS.open("rb") as stream:
        for r in selected:
            firm,app=r[4:6]
            pos=positions[firm,app]
            doc=doc_at(stream,pos,app)
            rows.append((*r,pos,doc[0]))
    store_table(EXAMPLES,["industry","ipc_main_group","side","lead_firm","firm","app","year",
                           "start","matched_groups","ipc_and_rule","source_offset","title"],rows)
