"""Stage 4. Exact accounting of industry green shares under three fixed classifications."""
import argparse
from collections import Counter
from itertools import combinations
import json
from pathlib import Path
from statistics import median
import numpy as np
import pandas as pd

from portfolio_accounting import summarize
from portfolio_paths import (APPLICATIONS, CASE_COUNTS, EXAMPLES, FIRMS, GTIS, INVENTORY_JS,
    JUDGMENTS, KEY, NAMES, PERIODS, RESULT, ROOT, SCHEMES, TRACE, BASIC, CITATION,
    FINANCE, LISTINGS, OWNER, PROFILES, file_hash, staged)

DEFS = ("wipo","strict","gtis")
SIGN_NAMES = ("down","flat","up")

def load_frame(path=FIRMS):
    x = pd.read_csv(path, dtype={"firm": str})
    assert not x.duplicated(["firm","start"]).any()
    assert set(x.start)==set(PERIODS) and (x.end==x.start+2).all()
    assert (x[list(DEFS)].max(axis=1)<=x.known).all()
    assert (x.both<=x[["strict","wipo"]].min(axis=1)).all()
    assert (x.strict+x.wipo-x.both<=x.known).all() and (x.known<=x.apps).all()
    a,b = (x[x.start==t].set_index("firm").sort_index() for t in PERIODS)
    assert a.index.equals(b.index) and a.industry.equals(b.industry)
    names = a.name_2016
    assert names.index.is_unique and names.equals(b.name_2016)
    return a,b,names

def baseline_groups(a):
    """Ex ante volume rank among active parents in each 2016 sector, ties included."""
    out=pd.Series(False,index=a.index)
    for _,g in a[a.known>0].groupby("industry"):
        pos=(len(g)+9)//10
        cutoff=g.known.nlargest(pos).iloc[-1]
        out.loc[g.index]=g.known.ge(cutoff)
    return out

def make_row(a,b,large,names):
    rows={}
    active=(a.known>0)&(b.known>0)
    changes={}
    n0,n1=int(a.known.sum()),int(b.known.sum())
    for definition in DEFS:
        g0,g1=a[definition],b[definition]
        aa=a[["apps","known",definition]].to_numpy()
        bb=b[["apps","known",definition]].to_numpy()
        parts=summarize(aa,bb)
        # Integer numerators give exact signs and preserve all ties in leader rank.
        numer=g1*n0-g0*n1
        contrib=100*numer/(n0*n1)
        leaders=numer.index[numer.eq(numer.max()) & numer.gt(0)].tolist()
        changes[definition]=np.sign((g1*a.known-g0*b.known)[active]).astype(int)
        groups={}
        masks={"baseline_large":large,"other_baseline":a.known.gt(0)&~large,
               "newly_observed":a.known.eq(0)&b.known.gt(0)}
        for label,m in masks.items():
            groups[label]={"firms":int(m.sum()), "n0":int(a.known[m].sum()),"n1":int(b.known[m].sum()),
                           "g0":int(g0[m].sum()),"g1":int(g1[m].sum()),"net_pp":float(contrib[m].sum())}
        assert np.isclose(contrib.sum(),parts["delta_pp"]) and np.isclose(
            sum(r["net_pp"] for r in groups.values()),parts["delta_pp"])
        vals={k:float(parts[k]) for k in ("green_share0_pct","green_share1_pct","delta_pp","within_pp",
                                           "between_pp","appear_pp","disappear_pp","common_equal_change_pp")}
        vals.update({k:int(parts[k]) for k in ("green0","green1","common_up","common_flat","common_down")})
        vals.update(leading_ids=leaders,leading_names=[names.at[i] for i in leaders],
                    leader_pp=float(contrib.max()) if leaders else None,groups=groups)
        rows[definition]=vals
    matrix=[[int(((changes["wipo"]==i)&(changes["strict"]==j)).sum()) for j in (-1,0,1)] for i in (-1,0,1)]
    assert sum(map(sum,matrix))==active.sum()
    ls,rs=(set(rows[d]["leading_ids"]) for d in ("wipo","strict"))
    relation=("unavailable" if not ls or not rs else "same_unique" if len(ls)==len(rs)==1 and ls==rs
              else "disjoint" if ls.isdisjoint(rs) else "overlap_tied")
    return dict(frame=len(a),continuing=int(active.sum()),appearing=int(((a.known==0)&(b.known>0)).sum()),
                disappearing=int(((a.known>0)&(b.known==0)).sum()),neither=int(((a.known==0)&(b.known==0)).sum()),
                apps0=int(a.apps.sum()),apps1=int(b.apps.sum()),n0=n0,n1=n1,
                overlap0=int(a.both.sum()),overlap1=int(b.both.sum()),
                strict_vintage_early_only_pp=rows["strict"]["delta_pp"]-100*int(a.vintage_unresolved.sum())/n0,
                supported=bool(active.sum()>=20 and min(n0,n1)>=100),direction_matrix=matrix,
                leader_relation=relation,**rows)

def sector_mix(sectors,pooled,d):
    within=between=0.
    for v in sectors.values():
        w0,w1=v["n0"]/pooled["n0"],v["n1"]/pooled["n1"]
        p0,p1=v[d]["green_share0_pct"],v[d]["green_share1_pct"]
        within+=(w0+w1)*(p1-p0)/2
        between+=(p0+p1)*(w1-w0)/2
    assert np.isclose(within+between,pooled[d]["delta_pp"])
    return {"within_sectors_pp":within,"sector_weight_shift_pp":between}

def case_evidence(a,b,sectors,names):
    t=pd.read_csv(TRACE,dtype={"firm":str})
    receipts=pd.read_csv(EXAMPLES,dtype={"app":str})
    out={}
    for sec in ("C26","C39"):
        v=sectors[sec]; sub=t[t.industry==sec]
        firm=sub.groupby("firm").gap_pp.sum()
        tech=sub.groupby("ipc_main_group").gap_pp.sum()
        total=v["wipo"]["delta_pp"]-v["strict"]["delta_pp"]
        assert np.isclose(tech.sum(),total)
        focus=firm.abs().nlargest(2).index
        firm_rows=[]
        for f in focus:
            effects={d:float(100*(b.at[f,d]/v["n1"]-a.at[f,d]/v["n0"])) for d in DEFS}
            assert np.isclose(effects["wipo"]-effects["strict"],firm[f])
            firm_rows.append(dict(firm=f,name=names.at[f],gap_pp=firm[f],**effects))
        out[sec]=dict(gap_pp=total,largest_firms=firm_rows,
                      largest_groups=tech.loc[tech.abs().nlargest(3).index].to_dict(),
                      docs=int(receipts.loc[receipts.industry.eq(sec),"app"].nunique()))
    return out

def masked_reading():
    assert file_hash(JUDGMENTS)=="17c7e356c506df73a877fa7ab0e5d194e62f86c1b0147e694a0781145552a2ce"
    a=pd.read_csv(KEY); b=pd.read_csv(JUDGMENTS)
    assert len(a)==len(b) and set(a.case)==set(b.case)
    x=a.merge(b,on="case",validate="one_to_one")
    return {k:{"n":len(g),**{s:int((g.label==s).sum()) for s in
            ("primary","secondary","unstated","uncertain")}} for k,g in x.groupby("group")}

def compare_definitions(a,b,sectors,supporting,names):
    comparisons, gaps, cases = {}, {}, {}
    for left,right in combinations(DEFS,2):
        key=f"{left}_vs_{right}"
        cells=Counter()
        diffs=[]
        for sec in supporting:
            row=sectors[sec]
            l,r=row[left],row[right]
            num=lambda v: v["green1"]*row["n0"]-v["green0"]*row["n1"]
            flip=np.sign(num(l))!=np.sign(num(r))
            leader=l["leading_ids"]!=r["leading_ids"]
            cells["both" if flip and leader else "direction_only" if flip else "leader_only" if leader else "neither"]+=1
            diffs.append(abs(l["delta_pp"]-r["delta_pp"]))
        comparisons[key]=dict(cells)
        gaps[key]=float(np.median(diffs))
    for sec in ("C26","C39"):
        row=sectors[sec]
        ids=a.index[a.industry.eq(sec)]
        credit={d:100*(b.loc[ids,d]*row["n0"]-a.loc[ids,d]*row["n1"])/(row["n0"]*row["n1"]) for d in DEFS}
        selected={f for d in DEFS for f in row[d]["leading_ids"]}
        selected.update((credit[l]-credit[r]).abs().idxmax() for l,r in combinations(DEFS,2))
        cases[sec]={f:dict(name=names.at[f],**{d:float(credit[d].at[f]) for d in DEFS}) for f in sorted(selected)}
    return dict(cross_comparisons=comparisons,median_absolute_sector_gap_pp=gaps,case_firm_contributions_pp=cases)

def supplemental_check(a,b,sectors,supporting):
    rows={}
    for sec in supporting:
        idx=a.index[a.industry.eq(sec)]
        n0,n1=(int((v.known+v.supp_known).loc[idx].sum()) for v in (a,b))
        g0,g1=((v.wipo+v.supp_wipo).loc[idx] for v in (a,b))
        credit=g1*n0-g0*n1
        leaders=credit.index[credit.eq(credit.max()) & credit.gt(0)].tolist()
        delta=100*int(credit.sum())/(n0*n1)
        v=sectors[sec]["wipo"]
        rows[sec]=dict(delta_pp=delta,leading_ids=leaders,direction_changed=bool(np.sign(delta)!=np.sign(v["delta_pp"])),
                       leader_changed=leaders!=v["leading_ids"])
    return dict(additional_issuer_applications=int(a.supp_apps.sum()+b.supp_apps.sum()),industries=rows)

def baseline_results(a, b, names):
    large=baseline_groups(a)
    sectors={}
    for sector,group in a.groupby("industry"):
        assert group.industry_name.nunique()==1
        idx=group.index
        sectors[sector]=make_row(group,b.loc[idx],large.loc[idx],names)
        sectors[sector]["name"]=group.industry_name.iloc[0]
    pooled=make_row(a,b,large,names)
    supporting=[k for k,v in sectors.items() if v["supported"]]
    pairs=Counter()
    for key in supporting:
        v=sectors[key]
        signs=[np.sign(v[d]["delta_pp"]) for d in ("wipo","strict")]
        pattern="same_direction" if signs[0]==signs[1] else "opposite" if signs[0]*signs[1]<0 else "one_flat"
        pairs[pattern,v["leader_relation"]]+=1
    return {"windows":[[2017,2019],[2020,2022]],"direction_order":SIGN_NAMES,"pooled":pooled,
           "industries":sectors,"supported":supporting,
           "direction_and_leader":[dict(direction=k[0],leaders=k[1],count=n) for k,n in sorted(pairs.items())],
           "sector_mix":{d:sector_mix(sectors,pooled,d) for d in DEFS}}


def core_replication(path):
    """Reconstruct the main-window tables and benchmark from two firm-window rows per parent."""
    from analyze_portfolio_ranking import compare_counts, totals
    from audit_portfolio_measurement import summarize_volume_reference, volume_reference

    a, b, names = load_frame(path)
    facts = baseline_results(a, b, names)
    early, late = (x[["known", *DEFS]].to_dict("index") for x in (a, b))
    ranks, references = {}, {}
    for sector in facts["supported"]:
        firms = a.index[a.industry.eq(sector)]
        first = {firm: early[firm] for firm in firms}
        second = {firm: late[firm] for firm in firms}
        rank = compare_counts(first, second)
        ranks[sector] = rank
        pairs = {firm: (first[firm], second[firm]) for firm in firms}
        references[sector] = volume_reference(pairs, rank["at_k"]["3"]["common_ids"])
    overlaps = [rank["positive_overlap"] for rank in ranks.values()
                if rank["positive_overlap"] is not None]
    return {
        "firm_windows_sha256": file_hash(path),
        **facts,
        "baseline_ranking": {
            "baseline_overlap_counts": totals(ranks.values()),
            "main_positive_overlap_summary": {
                "defined": len(overlaps), "median": median(overlaps) if overlaps else None,
            },
            "industries": ranks,
        },
        "volume_reference": {
            "industries": references, "summary": summarize_volume_reference(references),
        },
    }


def calculate():
    a,b,names=load_frame()
    facts = baseline_results(a, b, names)
    sectors, supporting = facts["industries"], facts["supported"]
    case_counts=json.loads(CASE_COUNTS.read_text("utf8"))
    facts.update({**case_counts,"case_evidence":case_evidence(a,b,sectors,names),
           "masked_reading":masked_reading(),
           "source_sha256":{p.relative_to(ROOT).as_posix():file_hash(p) for p in
                            (FIRMS,NAMES,APPLICATIONS,CASE_COUNTS,TRACE,EXAMPLES,KEY,JUDGMENTS,INVENTORY_JS,GTIS,
                             BASIC,CITATION,FINANCE,LISTINGS,OWNER,PROFILES,*SCHEMES)},
           "reference_sha256":[file_hash(p) for p in SCHEMES]})
    facts.update(compare_definitions(a,b,sectors,supporting,names))
    facts["supplemental_name_check"] = supplemental_check(a,b,sectors,supporting)
    with staged(RESULT) as dest:
        dest.write_text(json.dumps(facts,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf8")
    print(f"{len(a)} parents, {len(sectors)} industries, {len(supporting)} supported. {RESULT.name}")

if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--core", type=Path, metavar="FIRM_WINDOWS",
                        help="print main-window results as JSON using only this firm-window CSV")
    args = parser.parse_args()
    if args.core is None:
        calculate()
    else:
        print(json.dumps(core_replication(args.core), ensure_ascii=False, indent=2, allow_nan=False))
