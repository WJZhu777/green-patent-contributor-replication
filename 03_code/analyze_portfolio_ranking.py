"""Measure contributor overlap across three definitions and fixed window perturbations."""
import argparse
from itertools import combinations, product
import json
from fractions import Fraction
from statistics import median

from analyze_portfolio_robustness import (
    ALTERNATE, MAIN, RULES, alternate_windows, annual_counts, read_windows)
from portfolio_paths import (APPLICATIONS, FIRMS, GTIS, INVENTORY_JS, RANKING, RESULT,
    ROBUSTNESS, ROOT, SCHEMES, file_hash, staged)

TOP_K = (2, 3, 5)


def compare(windows, firms, annual):
    early, late = (
        {firm: {field: sum(annual[firm, year][field] for year in years)
                for field in ("known", *RULES)} for firm in firms}
        for years in windows
    )
    return compare_counts(early, late)


def compare_counts(early, late):
    """Rank two windows of firm counts on the shared industry denominators."""
    firms = early.keys()
    n0, n1 = (sum(row["known"] for row in window.values()) for window in (early, late))
    continuing = sum(early[f]["known"] > 0 and late[f]["known"] > 0 for f in firms)
    out = {"known":[n0,n1],"continuing":continuing}
    if min(n0,n1)<100 or continuing<20:
        return out
    rules, shares = {}, []
    for d in RULES:
        # Positive integer numerators preserve exact ties. The common sector
        # denominator drops out when normalizing over positive contributors.
        numer = {f: late[f][d] * n0 - early[f][d] * n1 for f in firms}
        ordered = sorted((f for f in firms if numer[f]>0),key=lambda f:(-numer[f],f))
        total = sum(numer[f] for f in ordered)
        shares.append({f:Fraction(numer[f],total) for f in ordered})
        shortlist = {}
        for k in (1,*TOP_K):
            threshold = numer[ordered[min(k,len(ordered))-1]] if ordered else 0
            shortlist[str(k)] = sorted(f for f in ordered if numer[f]>=threshold)
        rules[d] = {"positive_firms":len(ordered),"shortlist":shortlist}
    at_k = {}
    for k in (1,*TOP_K):
        lists = [set(v["shortlist"][str(k)]) for v in rules.values()]
        at_k[str(k)] = {"common_ids":sorted(set.intersection(*lists)),
                        "same_nonempty_set":bool(lists[0]) and lists[0]==lists[1]==lists[2]}
    common = shares[0].keys() & shares[1].keys() & shares[2].keys()
    overlap = float(sum(min(regime[f] for regime in shares) for f in common)) if all(shares) else None
    return {**out,"rules":rules,"at_k":at_k,"positive_overlap":overlap}


def totals(rows):
    return {str(k):{
        "industries_with_common_firm":sum(bool(r["at_k"][str(k)]["common_ids"]) for r in rows),
        "industries_same_set":sum(r["at_k"][str(k)]["same_nonempty_set"] for r in rows),
    } for k in (1,*TOP_K)}


def calculate():
    model = json.loads(RESULT.read_text("utf8"))
    check = json.loads(ROBUSTNESS.read_text("utf8"))
    files = (FIRMS,APPLICATIONS,RESULT,ROBUSTNESS,INVENTORY_JS,GTIS,*SCHEMES)
    fingerprints = {p.relative_to(ROOT).as_posix():file_hash(p) for p in files}
    if any(fingerprints.get(name)!=value for name,value in check["source_sha256"].items()):
        raise ValueError("Inputs differ from the published robustness run")
    frame = read_windows(FIRMS)
    annual = annual_counts()
    alternate_windows(frame,annual)  # Checks annual re-aggregation against the main model data.
    main_years = tuple(tuple(range(a,b+1)) for a,b in MAIN)
    alternate_years = tuple(tuple(range(a,b+1)) for a,b in ALTERNATE)
    variants = list(product(*(combinations(years,2) for years in main_years)))
    sectors = {}
    comparable = kept_first = kept_three = 0
    for s in model["supported"]:
        firms = sorted(f for (f,a),v in frame.items() if a==MAIN[0][0] and v["industry"]==s)
        base = compare(main_years,firms,annual)
        for d in RULES:
            if base["rules"][d]["shortlist"]["1"]!=model["industries"][s][d]["leading_ids"]:
                raise ValueError(f"Main leader differs: {s}/{d}")
        trials = [{"years":pair,**compare(pair,firms,annual)} for pair in variants]
        previous = next(r for r in trials if r["years"]==alternate_years)
        expected = check["alternate"][s]
        if ([*previous["known"],previous["continuing"],"rules" in previous] !=
                [expected["n0"],expected["n1"],expected["continuing"],expected["supported"]]):
            raise ValueError(f"Alternate support differs: {s}")
        if expected["supported"] and any(previous["rules"][d]["shortlist"]["1"]!=expected["rules"][d]["leader_ids"] for d in RULES):
            raise ValueError(f"Alternate leader differs: {s}")
        supported = [r for r in trials if "rules" in r]
        for variant in supported:
            comparable += len(RULES)
            for d in RULES:
                lookup,new = (r["rules"][d]["shortlist"] for r in (base,variant))
                kept_first += bool(lookup["1"]) and lookup["1"]==new["1"]
                kept_three += bool(lookup["3"]) and lookup["3"]==new["3"]
        fixed = {}
        for k in ("1","3"):
            across = [set(r["at_k"][k]["common_ids"]) for r in (base,*supported)]
            fixed[k] = sorted(set.intersection(*across))
        sectors[s] = {"name":model["industries"][s]["name"],"main":base,"variants":trials,
                      "supported_variants":len(supported),"common_all_supported":fixed}
    scores = [s["main"]["positive_overlap"] for s in sectors.values() if s["main"]["positive_overlap"] is not None]
    full_support = [s for s,v in sectors.items() if v["supported_variants"]==len(variants)]
    return {
        "source_sha256":fingerprints,"main_years":main_years,"alternate_years":alternate_years,
        "baseline_overlap_counts":totals([s["main"] for s in sectors.values()]),
        "main_positive_overlap_summary":{"defined":len(scores),"median":median(scores) if scores else None},
        "timing_retention":{"comparisons":comparable,"kept_leader":kept_first,"kept_top3":kept_three},
        "full_support":full_support,
        "full_support_common_leader":[s for s in full_support if sectors[s]["common_all_supported"]["1"]],
        "full_support_common_top3":[s for s in full_support if sectors[s]["common_all_supported"]["3"]],
        "industries":sectors,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check",action="store_true",help="Recompute and compare without writing")
    args = parser.parse_args()
    result = calculate()
    data = (json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+"\n").encode("utf8")
    if not RANKING.exists() or RANKING.read_bytes()!=data:
        if args.check:
            raise ValueError(f"Missing or stale output: {RANKING.name}")
        with staged(RANKING) as tmp:
            tmp.write_bytes(data)
    print(json.dumps({k:v for k,v in result.items() if k not in ("industries","source_sha256")},ensure_ascii=False))


if __name__=="__main__":
    main()
