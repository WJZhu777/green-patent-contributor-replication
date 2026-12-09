"""Reproduce bounded filing-volume, name-coverage and classification diagnostics."""

import argparse
from collections import Counter, defaultdict
import csv
from fractions import Fraction
from functools import lru_cache
import gzip
import json

from analyze_portfolio_robustness import RULES, read_windows
from portfolio_paths import (
    APPLICATIONS, FIRMS, GTIS, INVENTORY_JS, MEASUREMENT, NAMES, RANKING, RESULT, ROBUSTNESS, ROOT, SCHEMES, file_hash, staged
)

WINDOWS = (2017, 2020)
H10K_SOLAR_MAIN_GROUP = "H10K30/00"
H10K_SOLAR_PREFIX = H10K_SOLAR_MAIN_GROUP.removesuffix("00")
H10K_SOLAR_EXACT = ("H10K39/10", "H10K39/12", "H10K39/15", "H10K39/18")


def top_positive(values, k):
    positive = sorted((value for value in values.values() if value > 0), reverse=True)
    if not positive:
        return []
    cutoff = positive[min(k, len(positive)) - 1]
    return sorted(firm for firm, value in values.items() if value >= cutoff)


def sums(pairs, field):
    return [sum(int(row[field]) for row in period) for period in zip(*pairs.values())]


def contribution(pairs, rule, denominators):
    n0, n1 = denominators
    return {firm: 100 * (Fraction(int(b[rule]), n1) - Fraction(int(a[rule]), n0))
            for firm, (a, b) in pairs.items()}


def volume_reference(pairs, observed):
    n0, n1 = sums(pairs, "known")
    results = {}
    for rule in RULES:
        g0, g1 = sums(pairs, rule)
        scores = {
            firm: 100 * (Fraction(int(late["known"]) * g1, n1**2)
                         - Fraction(int(early["known"]) * g0, n0**2))
            for firm, (early, late) in pairs.items()
        }
        results[rule] = {str(k): top_positive(scores, k) for k in (1, 3)}
    common = {str(k): sorted(set.intersection(*(set(row[str(k)]) for row in results.values())))
              for k in (1, 3)}
    return {
        "rule_lists": results, "common": common,
        "identical_top3": bool(common["3"]) and len({tuple(v["3"]) for v in results.values()}) == 1,
        "observed_common_top3": observed,
        "also_in_reference": sorted(set(observed) & set(common["3"])),
    }


def summarize_volume_reference(references):
    return {
        "supported": len(references),
        "common_top3": sum(bool(r["common"]["3"]) for r in references.values()),
        "identical_top3": sum(r["identical_top3"] for r in references.values()),
        "common_leader": sum(bool(r["common"]["1"]) for r in references.values()),
        "observed_shared_memberships": sum(len(r["observed_common_top3"]) for r in references.values()),
        "observed_also_on_reference": sum(len(r["also_in_reference"]) for r in references.values()),
        "reference_shared_memberships": sum(len(r["common"]["3"]) for r in references.values()),
    }


def ipc_bounds(pairs):
    a0, a1 = sums(pairs, "apps")
    n0, n1 = sums(pairs, "known")
    unknown = [a0 - n0, a1 - n1]
    bounds = {}
    for rule in RULES:
        g0, g1 = sums(pairs, rule)
        bounds[rule] = [
            100 * (g1 / a1 - (g0 + unknown[0]) / a0),
            100 * ((g1 + unknown[1]) / a1 - g0 / a0),
        ]
    u0, u1 = sums(pairs, "vintage_unresolved")
    g0, g1 = sums(pairs, "strict")
    nominal = 100 * (g1 / n1 - g0 / n0)
    return {
        "missing_ipc": unknown,
        "missing_ipc_change_bounds_pp": bounds,
        "cnipa_unresolved_among_classifiable": [u0, u1],
        "cnipa_unresolved_change_pp": {
            "nominal": nominal, "early_only": nominal - 100 * u0 / n0,
            "late_only": nominal + 100 * u1 / n1,
            "both": nominal + 100 * (u1 / n1 - u0 / n0),
        },
    }


def rank_snapshot(pairs):
    denominators = sums(pairs, "known")
    snapshot = {}
    for rule in RULES:
        scores = contribution(pairs, rule, denominators)
        delta = sum(scores.values())
        snapshot[rule] = {
            "direction": (delta > 0) - (delta < 0),
            "first": top_positive(scores, 1),
            "top3": top_positive(scores, 3),
        }
    return snapshot


def compare_ranks(before, after, rules):
    keys = ("direction", "first", "top3")
    changes = {key: sum(before[rule][key] != after[rule][key] for rule in rules) for key in keys}
    common_before, common_after = (
        set.intersection(*(set(row["top3"]) for row in snapshot.values()))
        for snapshot in (before, after)
    )
    return {
        "by_rule": after,
        "changed": changes,
        "common_top3": sorted(common_after),
        "retained_common_top3": sorted(common_before & common_after),
        "identical_top3": bool(common_after) and len({tuple(row["top3"]) for row in after.values()}) == 1,
    }


def missing_ipc_scenario(pairs, *, early_green=False, late_green=False):
    """Include all matches and optionally assign unusable IPC to green within a window."""
    return {
        firm: tuple(dict(
            row, known=row["apps"],
            **{rule: int(row[rule]) + green * (int(row["apps"]) - int(row["known"]))
               for rule in RULES},
        ) for row, green in zip(rows, (early_green, late_green)))
        for firm, rows in pairs.items()
    }


def rank_sensitivity(industries, supported, expanded_industries):
    rules_by_scenario = {
        "baseline": RULES, "missing_non_green": RULES, "missing_early_green": RULES,
        "missing_late_green": RULES,
        "strict_early_unresolved_green": ("strict",), "supplemental_names": RULES,
    }
    details = {key: {} for key in rules_by_scenario}
    for sector, rank in supported.items():
        pairs = industries[sector]
        main = rank_snapshot(pairs)
        for rule, row in main.items():
            shortlists = rank["main"]["rules"][rule]["shortlist"]
            if row["first"] != shortlists["1"] or row["top3"] != shortlists["3"]:
                raise ValueError(f"Main rankings do not reconcile for {sector} / {rule}")
        alternatives = {
            "baseline": main,
            "missing_non_green": rank_snapshot(missing_ipc_scenario(pairs)),
            "missing_early_green": rank_snapshot(missing_ipc_scenario(pairs, early_green=True)),
            "missing_late_green": rank_snapshot(missing_ipc_scenario(pairs, late_green=True)),
            "strict_early_unresolved_green": rank_snapshot({
                firm: (dict(early, strict=int(early["strict"]) + int(early["vintage_unresolved"])), late)
                for firm, (early, late) in pairs.items()
            }),
            "supplemental_names": rank_snapshot(expanded_industries[sector]),
        }
        for name, snapshot in alternatives.items():
            details[name][sector] = compare_ranks(main, snapshot, rules_by_scenario[name])

    summary = {}
    for name, outcomes in details.items():
        rows = list(outcomes.values())
        summary[name] = {
            "industries": len(rows),
            "industry_rule_comparisons": len(rows) * len(rules_by_scenario[name]),
            **{f"changed_{key}": sum(row["changed"][key] for row in rows)
               for key in ("direction", "first", "top3")},
            "industries_with_common_top3": sum(bool(row["common_top3"]) for row in rows),
            "industries_with_identical_top3": sum(row["identical_top3"] for row in rows),
            "common_memberships": sum(len(row["common_top3"]) for row in rows),
            "retained_baseline_memberships": sum(len(row["retained_common_top3"]) for row in rows),
            "industries_retaining_common_baseline_firm": sum(bool(row["retained_common_top3"]) for row in rows),
        }
    return {"summary": summary, "industry_detail": details}


def scan_index(electronics):
    from portfolio_taxonomies import Inventory, classifier, gtis_rules, legacy_entries

    entries = legacy_entries()
    clauses = [r for r in entries if r["ipc_expression"] == "H10K" and "Photovoltaics" in r["topic"]]
    if len(clauses) != 1:
        raise ValueError("Expected one frozen H10K photovoltaics clause")
    wipo = Inventory(entries)
    ablated = Inventory([r for r in entries if r != clauses[0]])
    cnipa = classifier(*SCHEMES)
    gtis = gtis_rules()
    aliases, electronics_counts = defaultdict(Counter), defaultdict(Counter)
    joint = Counter()
    with gzip.open(APPLICATIONS, "rt", encoding="utf8", newline="") as source:
        for row in csv.DictReader(source):
            firm, ipc = row["firm"], row["ipc"]
            t = WINDOWS[0] if int(row["year"]) < WINDOWS[1] else WINDOWS[1]
            if row["profile"] == "0":
                hit, known, _ = wipo.classify(ipc)
                aliases[firm, t].update(apps=1, known=known, wipo=hit, strict=cnipa(ipc)[0],
                                        gtis=int(any(gtis(k) for k in ipc.split(";") if k)))
            else:
                if row["profile"] != "1":
                    raise ValueError("Unexpected name coverage flag")
                joint[row["app"]] += 1
                if firm in electronics:
                    hit, known, _ = wipo.classify(ipc)
                    remaining = ablated.classify(ipc)[0]
                    solar_hit = any(
                        symbol.startswith(H10K_SOLAR_PREFIX)
                        or symbol in H10K_SOLAR_EXACT for symbol in ipc.split(";")
                    )
                    electronics_counts[firm, t].update(
                        known=known, wipo=hit, ablated=remaining, solar=int(remaining or solar_hit)
                    )
    return aliases, electronics_counts, joint


def legacy_subgroup_sensitivity(frame, industries, supported):
    """Replace only named subgroup prefixes with the archived IPC parent links."""
    from portfolio_taxonomies import Inventory, ancestry, legacy_entries

    # Prefer 2023.01 wherever both trees contain a symbol.
    ancestors = ancestry(SCHEMES[2])
    ancestors.update(ancestry(SCHEMES[1]))
    entries = legacy_entries()
    lexical = Inventory(entries)
    tree = Inventory(entries, subgroup_ancestors=ancestors)

    @lru_cache(maxsize=None)
    def labels(symbol):
        return lexical.classify(symbol)[0], tree.classify(symbol)[0]

    counts = defaultdict(Counter)
    gained, lost = Counter(), Counter()
    with gzip.open(APPLICATIONS, "rt", encoding="utf8", newline="") as stream:
        for row in csv.DictReader(stream):
            if row["profile"] != "1" or not row["ipc"]:
                continue
            start = WINDOWS[0] if int(row["year"]) < WINDOWS[1] else WINDOWS[1]
            flags = [labels(symbol) for symbol in row["ipc"].split(";")]
            before, after = (any(column) for column in zip(*flags))
            counts[row["firm"], start].update(known=1, baseline=before, tree=after)
            gained[start] += after and not before
            lost[start] += before and not after
    if counts.keys() - frame.keys():
        raise ValueError("Subgroup check contains a firm outside the fixed frame")
    for key, row in frame.items():
        if (counts[key]["known"], counts[key]["baseline"]) != (int(row["known"]), int(row["wipo"])):
            raise ValueError(f"Legacy baseline does not reconcile: {key}")

    totals = [sum((counts[key] for key in frame if key[1] == start), Counter()) for start in WINDOWS]
    changes_pp = {method: 100 * (totals[1][method] / totals[1]["known"]
                                  - totals[0][method] / totals[0]["known"])
                  for method in ("baseline", "tree")}
    detail = {}
    for sector in supported:
        pairs = industries[sector]
        alternative = {
            firm: tuple(dict(row, wipo=counts[firm, start]["tree"])
                        for row, start in zip(rows, WINDOWS))
            for firm, rows in pairs.items()
        }
        detail[sector] = compare_ranks(rank_snapshot(pairs), rank_snapshot(alternative), ("wipo",))
    return {
        "gained_by_window": [gained[start] for start in WINDOWS],
        "lost_by_window": [lost[start] for start in WINDOWS],
        "pooled_change_pp": changes_pp,
        "changed_industries": {field: sorted(s for s, row in detail.items() if row["changed"][field])
                               for field in ("direction", "first", "top3")},
        "three_rule_common_top3": {s: row["common_top3"] for s, row in detail.items()},
    }


def calculate():
    fingerprints = {p.relative_to(ROOT).as_posix(): file_hash(p)
                    for p in (APPLICATIONS, FIRMS, GTIS, INVENTORY_JS, RANKING, RESULT, ROBUSTNESS, *SCHEMES)}
    ranking = json.loads(RANKING.read_text("utf8"))
    for source, digest in ranking["source_sha256"].items():
        if fingerprints[source] != digest:
            raise ValueError(f"Ranking inputs differ at {source}")
    frame = read_windows(FIRMS)
    industries = defaultdict(dict)
    for (firm, start), row in frame.items():
        if start == WINDOWS[0]:
            industries[row["industry"]][firm] = tuple(frame[firm, t] for t in WINDOWS)
    supported = ranking["industries"]
    references = {s: volume_reference(industries[s], result["main"]["at_k"]["3"]["common_ids"])
                  for s, result in supported.items()}
    all_firms = {firm: pair for sector in industries.values() for firm, pair in sector.items()}
    ipc = {s: ipc_bounds(industries[s]) for s in supported}
    ipc["pooled"] = ipc_bounds(all_firms)

    electronics = industries["C39"]
    aliases, electronics_counts, joint = scan_index(electronics)
    changed = []
    expanded_industries = {}
    for s, rank in supported.items():
        pairs = industries[s]
        expanded = {}
        for firm, rows in pairs.items():
            supplemental = [aliases[firm, t] for t in WINDOWS]
            for row, extra in zip(rows, supplemental):
                if any(int(row[f"supp_{k}"]) != extra[k] for k in ("apps", "known", "wipo")):
                    raise ValueError(f"Supplemental counts disagree for {firm}")
            expanded[firm] = tuple({k: int(r[k]) + extra[k] for k in ("known", *RULES)}
                                   for r, extra in zip(rows, supplemental))
        expanded_industries[s] = expanded
        for rule in RULES:
            base = contribution(pairs, rule, sums(pairs, "known"))
            alt = contribution(expanded, rule, sums(expanded, "known"))
            before, after = top_positive(base, 1), top_positive(alt, 1)
            base_change, alt_change = sum(base.values()), sum(alt.values())
            base_sign = (base_change > 0) - (base_change < 0)
            alt_sign = (alt_change > 0) - (alt_change < 0)
            if before != rank["main"]["rules"][rule]["shortlist"]["1"]:
                raise ValueError(f"Unexpected baseline leader in {s} / {rule}")
            if before != after or base_sign != alt_sign:
                changed.append({"industry": s, "rule": rule, "leader_before": before,
                                "leader_after": after, "change_before_pp": float(base_change),
                                "change_after_pp": float(alt_change), "same_direction": base_sign == alt_sign})

    ec = {firm: tuple(electronics_counts[firm, t] for t in WINDOWS) for firm in electronics}
    for firm, rows in electronics.items():
        for base, scan in zip(rows, ec[firm]):
            if any(int(base[k]) != scan[k] for k in ("known", "wipo")):
                raise ValueError(f"Electronics index and firm windows differ for {firm}")
    denominators = sums(ec, "known")
    baseline, without = (contribution(ec, rule, denominators) for rule in ("wipo", "ablated"))
    original = top_positive(baseline, 1)
    after = top_positive(without, 1)
    dropped = [a - b for a, b in zip(sums(ec, "wipo"), sums(ec, "ablated"))]
    h10k = {"denominators": denominators, "filings_dependent_on_clause": dropped,
            "original_change_pp": float(sum(baseline.values())),
            "ablated_change_pp": float(sum(without.values())),
            "original_leaders": original, "ablated_leaders": after,
            "original_contributions_pp": {f: float(baseline[f]) for f in sorted(set(original + after))},
            "ablated_contributions_pp": {f: float(without[f]) for f in sorted(set(original + after))}}
    solar = contribution(ec, "solar", denominators)
    h10k["solar_replacement"] = {
        "main_group_with_descendants": H10K_SOLAR_MAIN_GROUP, "exact_symbols": list(H10K_SOLAR_EXACT),
        "change_pp": float(sum(solar.values())), "leaders": top_positive(solar, 1),
        "green_by_window": sums(ec, "solar"),
    }
    other_top3 = [set(supported["C39"]["main"]["rules"][rule]["shortlist"]["3"])
                  for rule in ("strict", "gtis")]
    h10k["top3_by_legacy_scenario"] = {}
    for name, scores in (("baseline", baseline), ("deletion", without), ("solar", solar)):
        top3 = top_positive(scores, 3)
        h10k["top3_by_legacy_scenario"][name] = {
            "legacy": top3, "common_to_three": sorted(set(top3).intersection(*other_top3))}
    published_h10k = json.loads(ROBUSTNESS.read_text("utf8"))["c39_h10k"]
    if dropped != published_h10k["dependent_filings"] or abs(
        h10k["ablated_change_pp"] - published_h10k["without_clause_delta_pp"]
    ) > 1e-10:
        raise ValueError("H10K ablation does not reconcile with published results")
    if sum(joint.values()) != sum(sums(all_firms, "apps")):
        raise ValueError("Joint application counts do not reconcile")

    return {
        "source_sha256": fingerprints,
        "volume_reference": {
            "industries": references,
            "summary": summarize_volume_reference(references),
        },
        "ipc": ipc,
        "rank_sensitivity": rank_sensitivity(industries, supported, expanded_industries),
        "supplemental_name_scenario": {"added_pairs": [sum(c["apps"] for (f, t), c in aliases.items() if t == start)
                                                       for start in WINDOWS],
                                       "comparisons": len(supported) * len(RULES), "changed": changed},
        "cohort_joint_applications": {"distinct": len(joint), "joint": sum(x > 1 for x in joint.values()),
                                      "excess_pairs": sum(x - 1 for x in joint.values())},
        "h10k_ablation": h10k,
        "legacy_subgroup_hierarchy": legacy_subgroup_sensitivity(frame, industries, supported),
    }


def trace_name_switch():
    """Isolate the verified former name in the sole industry with a leader switch."""
    audit = json.loads(MEASUREMENT.read_text("utf8"))
    for source, digest in audit["source_sha256"].items():
        if file_hash(ROOT / source) != digest:
            raise ValueError(f"Measurement inputs differ at {source}")
    changes = audit["supplemental_name_scenario"]["changed"]
    switches = [row for row in changes if row["leader_before"] != row["leader_after"]]
    if {(row["industry"], tuple(row["leader_before"]), tuple(row["leader_after"])) for row in switches} != {
        ("C31", ("601005",), ("000717",))
    } or {row["rule"] for row in switches} != set(RULES):
        raise ValueError("The reported leader switches no longer match the documented case")

    # Issuer filings confirming the legal names are linked in DATA_LINEAGE.md, section 74.
    former_leader, verified_firm, industry = "601005", "000717", "C31"
    with NAMES.open(encoding="utf-8-sig", newline="") as source:
        supplemental = [(row["firm"], row["raw"]) for row in csv.DictReader(source)
                        if row["firm"] in (former_leader, verified_firm) and row["profile"] == "0"]
    verified_name = "广东韶钢松山股份有限公司"
    if sorted(supplemental) != [(verified_firm, verified_name), (former_leader, "重庆钢铁（集团）有限责任公司")]:
        raise ValueError("Supplemental names differ from the two documented issuer checks")

    windows = read_windows(FIRMS)
    baseline = {firm: tuple(windows[firm, t] for t in WINDOWS) for (firm, start), row in windows.items()
                if start == WINDOWS[0] and row["industry"] == industry}
    aliases, _, _ = scan_index(set())
    added = [aliases[verified_firm, t] for t in WINDOWS]
    for row, extra in zip(baseline[verified_firm], added):
        if any(int(row[f"supp_{key}"]) != extra[key] for key in ("apps", "known", "wipo")):
            raise ValueError(f"Supplemental counts disagree for {verified_firm}")
    verified = baseline.copy()
    verified[verified_firm] = tuple({k: int(row[k]) + extra[k] for k in ("known", *RULES)}
                                    for row, extra in zip(baseline[verified_firm], added))

    results = {"industry": industry, "verified_firm": verified_firm, "verified_name": verified_name,
               "added_by_window": added, "scenarios": {}}
    for name, pairs in (("baseline", baseline), ("verified_former_name", verified)):
        denominators = sums(pairs, "known")
        scores = {rule: contribution(pairs, rule, denominators) for rule in RULES}
        results["scenarios"][name] = {
            "denominators": denominators,
            "rules": {rule: {"leader": top_positive(values, 1), "change_pp": float(sum(values.values()))}
                      for rule, values in scores.items()},
        }
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Recompute and compare without writing")
    mode.add_argument("--trace-name-switch", action="store_true", help="Print the verified former-name scenario")
    args = parser.parse_args()
    if args.trace_name_switch:
        print(json.dumps(trace_name_switch(), ensure_ascii=False, indent=2))
        return
    result = calculate()
    if args.check:
        if json.loads(MEASUREMENT.read_text("utf8")) != result:
            raise ValueError("Saved measurement diagnostics differ")
    else:
        with staged(MEASUREMENT) as path:
            path.write_text(json.dumps(result, indent=2) + "\n", "utf8")
    print(json.dumps(result["volume_reference"]["summary"]))


if __name__ == "__main__":
    main()
