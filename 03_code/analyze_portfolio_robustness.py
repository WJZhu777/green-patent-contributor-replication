"""Reconcile three patent classifications, then evaluate one fixed alternative period."""
import argparse
from collections import Counter, defaultdict
import csv
from fractions import Fraction
import gzip
import hashlib
import io
import json

from portfolio_paths import (ALT_FIRMS, APPLICATIONS, FIRMS, GTIS, INVENTORY_JS,
    RESULT, ROBUSTNESS, ROOT, SCHEMES, file_hash, staged)

RULES = ("wipo", "strict", "gtis")
MAIN = ((2017, 2019), (2020, 2022))
ALTERNATE = ((2017, 2018), (2021, 2022))
COUNTS = ("apps", "known", *RULES)
GROUPS = {(False, False): "neither", (True, False): "direction_only",
          (False, True): "leader_only", (True, True): "both"}


def read_windows(path):
    with path.open(encoding="utf-8-sig", newline="") as source:
        rows = list(csv.DictReader(source))
    records = {(r["firm"], int(r["start"])): r for r in rows}
    if len(records) != len(rows):
        raise ValueError(f"Duplicate firm/window in {path.name}")
    return records


def annual_counts():
    from portfolio_taxonomies import Inventory, classifier, gtis_rules, legacy_entries
    wipo = Inventory(legacy_entries())
    strict = classifier(*SCHEMES)
    gtis = gtis_rules()
    counts = defaultdict(Counter)
    with gzip.open(APPLICATIONS, "rt", encoding="utf8", newline="") as source:
        previous = None
        for row in csv.DictReader(source):
            key = row["firm"], row["app"]
            year = int(row["year"])
            if (previous is not None and key <= previous) or year not in range(2017, 2023):
                raise ValueError(f"Invalid order or application year: {key}")
            previous = key
            if row["profile"] not in {"0", "1"}:
                raise ValueError(f"Invalid primary name flag: {key}")
            if row["profile"] == "1":
                ipc = row["ipc"]
                hit, known, _ = wipo.classify(ipc)
                cnipa = strict(ipc)[0]
                statistical = int(any(gtis(code) for code in ipc.split(";") if code))
                if known != bool(ipc) or max(hit, cnipa, statistical) > known:
                    raise ValueError(f"Inconsistent IPC classification: {key}")
                counts[key[0], year].update(apps=1, known=known, wipo=hit, strict=cnipa, gtis=statistical)
    return counts


def alternate_windows(main, annual):
    firms = sorted(f for f, t in main if t == MAIN[0][0])
    if (set(main) != {(f, t) for f in firms for t, _ in MAIN}
            or {f for f, _ in annual} - set(firms)):
        raise ValueError("Annual index and fixed firm frame differ")
    for (firm, start), row in main.items():
        end = dict(MAIN)[start]
        for metric in COUNTS:
            total = sum(annual[firm, year][metric] for year in range(start, end+1))
            if total != int(row[metric]):
                raise ValueError(f"Reclassified main window differs: {firm}/{start}/{metric}")
    metadata = ("firm", "industry", "industry_name", "name_2016")
    return [
        {**{key: main[firm, MAIN[0][0]][key] for key in metadata}, "start": start, "end": end,
         **{k: sum(annual[firm, year][k] for year in range(start, end+1)) for k in COUNTS}}
        for firm in firms for start, end in ALTERNATE
    ]


def summarize(rows, starts, industries):
    """Use integer numerators for directions and exact ranking, including ties."""
    grouped = defaultdict(lambda: defaultdict(dict))
    for r in rows:
        grouped[r["industry"]][int(r["start"])][r["firm"]] = r
    results = {}
    for sec in industries:
        a, b = (grouped[sec][start] for start in starts)
        if not a or set(a) != set(b):
            raise ValueError(f"Unpaired fixed frame: {sec}")
        n0, n1 = [sum(int(r["known"]) for r in v.values()) for v in (a, b)]
        continuing = sum(int(a[f]["known"])>0 and int(b[f]["known"])>0 for f in a)
        supported = min(n0, n1)>=100 and continuing>=20
        row = {"n0":n0, "n1":n1, "continuing":continuing, "supported":supported}
        results[sec] = row
        if not supported:
            continue
        rules = {}
        for rule in RULES:
            green0, green1 = [sum(int(r[rule]) for r in v.values()) for v in (a, b)]
            numer = {f:int(b[f][rule])*n0-int(a[f][rule])*n1 for f in a}
            ordered = sorted(numer, key=lambda f: (-numer[f],f))
            first, second = ordered[:2]
            leader_ids = [f for f in ordered if numer[f]==numer[first] and numer[first]>0]
            runner_ids = [f for f in ordered if numer[f]==numer[second]] if len(leader_ids)==1 else []
            total = sum(numer.values())
            def pp(value):
                return float(Fraction(100*value,n0*n1))
            rules[rule] = {
                "green0":green0, "green1":green1, "delta_pp":pp(total), "sign":(total>0)-(total<0),
                "leader_ids":leader_ids, "leader_names":[a[f]["name_2016"] for f in leader_ids],
                "leader_pp":pp(numer[first]) if leader_ids else None,
                "runner_ids":runner_ids, "runner_names":[a[f]["name_2016"] for f in runner_ids],
                "runner_pp":pp(numer[second]) if runner_ids else None,
                "lead_margin_pp":pp(numer[first]-numer[second]) if leader_ids else None,
            }
        differing_signs = len({r["sign"] for r in rules.values()})>1
        differing_leaders = len({tuple(r["leader_ids"]) for r in rules.values()})>1
        deltas = [r["delta_pp"] for r in rules.values()]
        row.update(rules=rules, comparison=GROUPS[differing_signs,differing_leaders],
                   span_pp=max(deltas)-min(deltas), nearest_zero_pp=min(map(abs,deltas)))
    return results


def case_h10k(model):
    serial = model["annual_cases"]["C39"]
    early, late = ([r for r in serial if start<=r["year"]<=end] for start,end in MAIN)
    p0, p1 = (sum(r["pv_rule_only"] for r in window) for window in (early, late))
    industry = model["industries"]["C39"]
    n0, n1 = industry["n0"], industry["n1"]
    if [sum(r["known"] for r in window) for window in (early,late)] != [n0,n1]:
        raise ValueError("C39 annual denominators differ from main windows")
    delta = industry["wipo"]["delta_pp"]
    dependence = float(100*(Fraction(p1,n1)-Fraction(p0,n0)))
    return {"dependent_filings":[p0,p1], "known":[n0,n1], "full_delta_pp":delta,
            "rule_contribution_pp":dependence, "without_clause_delta_pp":delta-dependence}


def calculate():
    paths = (APPLICATIONS,FIRMS,RESULT,INVENTORY_JS,GTIS,*SCHEMES)
    fingerprints = {p.relative_to(ROOT).as_posix():file_hash(p) for p in paths}
    frozen = json.loads(RESULT.read_text("utf8"))
    for p in paths:
        key = p.relative_to(ROOT).as_posix()
        if p!=RESULT and frozen["source_sha256"][key]!=fingerprints[key]:
            raise ValueError(f"Frozen main inputs differ: {key}")
    main_frame = read_windows(FIRMS)
    alt_frame = alternate_windows(main_frame,annual_counts())
    industries = frozen["supported"]
    main = summarize(main_frame.values(),[w[0] for w in MAIN],industries)
    alt = summarize(alt_frame,[w[0] for w in ALTERNATE],industries)
    for sec, row in main.items():
        current = frozen["industries"][sec]
        if not row["supported"] or any(row[k]!=current[k] for k in ("n0","n1","continuing")):
            raise ValueError(f"Main support mismatch: {sec}")
        for rule in RULES:
            r, expected = row["rules"][rule], current[rule]
            if (r["leader_ids"]!=expected["leading_ids"] or abs(r["delta_pp"]-expected["delta_pp"])>1e-10
                    or [r["green0"],r["green1"]]!=[expected["green0"],expected["green1"]]):
                raise ValueError(f"Main result mismatch: {sec}/{rule}")
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer,fieldnames=list(alt_frame[0]),lineterminator="\n")
    writer.writeheader()
    writer.writerows(alt_frame)
    payload = buffer.getvalue().encode("utf-8-sig")
    result = {
        "main_windows":MAIN, "alternate_windows":ALTERNATE, "main":main, "alternate":alt,
        "main_pattern_counts":{k:sum(r["comparison"]==k for r in main.values()) for k in GROUPS.values()},
        "alternate_supported":[s for s,r in alt.items() if r["supported"]],
        "c39_h10k":case_h10k(frozen),
        "alternate_firm_windows_sha256":hashlib.sha256(payload).hexdigest(),
        "source_sha256":fingerprints,
    }
    return payload, (json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+"\n").encode("utf8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check",action="store_true",help="Recompute and compare bytes without writing")
    args = parser.parse_args()
    for path, payload in zip((ALT_FIRMS,ROBUSTNESS),calculate()):
        if path.exists() and path.read_bytes()==payload:
            continue
        if args.check:
            raise ValueError(f"Stale or missing output: {path.name}")
        with staged(path) as tmp:
            tmp.write_bytes(payload)
    print("Verified two-window inputs and results." if args.check else "Updated alternate windows and robustness results.")


if __name__=="__main__":
    main()
