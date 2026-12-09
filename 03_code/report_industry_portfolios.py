"""Generate manuscript tables, figures and numeric passages from the integrated results."""
import argparse
import csv
import io
import json
from pathlib import Path
import re

from portfolio_paths import MEASUREMENT, ROOT, RESULT as MODEL, RANKING, ROBUSTNESS, TABLE as TAB3, file_hash, staged
TAB1=ROOT/"05_table_output/Table_1_Industry_Portfolio_Accounting.csv"
TAB2=ROOT/"05_table_output/Table_2_Industry_Direction_and_Leaders.csv"
FIG=ROOT/"04_figure_output/Figure_2_Industry_Portfolio_Comparison.png"
FIG_VECTOR=FIG.with_name("Fig2.eps")
FIG2=FIG.with_name("Figure_3_Industry_Contributor_Window_Stability.png")
FIG2_VECTOR=FIG.with_name("Fig3.eps")
DRAFT=ROOT/"08_manuscript/INDUSTRY_GREEN_PORTFOLIOS_RESULTS.md"
DEFS=("wipo","strict")
THREE=(*DEFS,"gtis")
PATTERNS={"neither":"方向和首位均一致","direction_only":"仅方向不同",
          "leader_only":"仅首位不同","both":"方向和首位均不同"}
RANK_COLUMNS = (
    ("次位企业","runner_names"), ("次位企业代码","runner_ids"),
    ("次位贡献_百分点","runner_pp"), ("首位领先_百分点","lead_margin_pp"),
)

def save_table(path,cols,rows):
    buf=io.StringIO(newline="")
    writer=csv.writer(buf)
    writer.writerow(cols)
    writer.writerows(rows)
    data=buf.getvalue().encode("utf-8-sig")
    if path.exists() and path.read_bytes()==data:
        return
    with staged(path) as temp:
        temp.write_bytes(data)

def sx(n):
    return f"{n:+.2f}".replace("-","−")

def table1_sources():
    """Yield the table label, displayed unit and exact path in the model result."""
    for k,label,unit in [
        ("green0","前期绿色申请数","母公司–申请"),("green1","后期绿色申请数","母公司–申请"),
        ("green_share0_pct","前期总体绿色占比","%"),("green_share1_pct","后期总体绿色占比","%"),
        ("delta_pp","总体净变化","百分点"),("within_pp","持续申请企业自身组合贡献","百分点"),
        ("between_pp","持续申请企业间权重变化贡献","百分点"),("appear_pp","仅后期有可分类申请的构成效应","百分点"),
        ("disappear_pp","仅前期有可分类申请的构成效应","百分点"),
        ("common_up","持续申请企业自身占比上升","家"),("common_flat","持续申请企业自身占比持平","家"),
        ("common_down","持续申请企业自身占比下降","家")]:
        yield label,unit,"pooled.{rule}."+k
    for k,label in [("baseline_large","前期大申请人净贡献"),("other_baseline","其他前期申请人净贡献"),
                    ("newly_observed","仅后期出现的申请人净贡献")]:
        yield label,"百分点","pooled.{rule}.groups."+k+".net_pp"
    for k,label in [("within_sectors_pp","行业内部变化贡献"),("sector_weight_shift_pp","行业间申请权重变化贡献")]:
        yield label,"百分点","sector_mix.{rule}."+k

def tables(m, robustness, *, emit=save_table):
    rows=[]
    for label,unit,formula in table1_sources():
        values=[]
        for rule in DEFS:
            value=m
            for key in formula.format(rule=rule).split("."):
                value=value[key]
            values.append(round(value,4) if isinstance(value,float) else value)
        rows.append([label,unit,*values])
    emit(TAB1,["指标","单位","WIPO清单代理","国知局全部涉及口径"],rows)
    rows=[]
    for s in m["supported"]:
        r=m["industries"][s]; row=[s,r["name"],r["n0"],r["n1"],r["continuing"]]
        for d in DEFS:
            v=r[d]
            row+=[round(v["delta_pp"],3),v["common_up"],"、".join(v["leading_names"]),
                  round(v["leader_pp"],3) if v["leader_pp"] is not None else ""]
        row+=["相同" if r["wipo"]["delta_pp"]*r["strict"]["delta_pp"]>0 else "相反" if
              r["wipo"]["delta_pp"]*r["strict"]["delta_pp"]<0 else "有零变动",
              {"same_unique":"同一企业","disjoint":"不同企业","overlap_tied":"并列且有交集",
               "unavailable":"无正贡献者"}[r["leader_relation"]]]
        rows.append(row)
    cols=["行业代码","行业名称","前期可分类申请数","后期可分类申请数","持续申请企业数"]
    for prefix in ["WIPO","国知局全部涉及"]:
        cols.extend(prefix+i for i in ["_变化_百分点","_自身占比上升企业数","_首位正贡献企业","_首位净贡献_百分点"])
    emit(TAB2,cols+["行业方向","首位企业比较"],rows)

    cols=["行业代码","行业名称","前期可分类申请数","后期可分类申请数"]
    rows=[]
    fields=["前期绿色申请数","后期绿色申请数","变化_百分点","首位企业","首位企业代码","首位贡献_百分点"]
    for d in THREE:
        cols.extend(f"{d}_{k}" for k in [*fields, *(k for k,_ in RANK_COLUMNS)])
    cols += ["三口径最大差幅_百分点","最接近零的变化绝对值_百分点","跨三口径判断"]
    for sec in m["supported"]:
        r=m["industries"][sec]
        diagnostics=robustness["main"][sec]
        row=[sec,r["name"],r["n0"],r["n1"]]
        for d in THREE:
            v=r[d]
            row.extend((v["green0"],v["green1"],v["delta_pp"]," / ".join(v["leading_names"]),
                        " / ".join(v["leading_ids"]),v["leader_pp"]))
            rank=diagnostics["rules"][d]
            row.extend((" / ".join(rank["runner_names"])," / ".join(rank["runner_ids"]),
                        rank["runner_pp"],rank["lead_margin_pp"]))
        row.extend((diagnostics["span_pp"],diagnostics["nearest_zero_pp"],PATTERNS[diagnostics["comparison"]]))
        rows.append(row)
    emit(TAB3,cols,rows)

def figure_industries(m, ranking):
    industry = m["industries"]
    ordered = sorted(m["supported"], key=lambda s: (-industry[s]["gtis"]["delta_pp"], s))
    if set(ordered) != set(ranking["industries"]):
        raise ValueError("Figure requires the same industries in the main and ranking results")
    short_labels = {"C39": "Electronics and communications"}
    labels = [short_labels.get(s, ENGLISH_INDUSTRIES[s]) for s in ordered]
    return ordered, labels


def save_figure(fig, png_path, eps_path):
    with staged(png_path) as png, staged(eps_path) as eps:
        fig.savefig(png, format="png", dpi=600, facecolor="white")
        fig.savefig(eps, format="eps", facecolor="white")


def plot(m, ranking):
    """Draw the industry estimates and contributor agreement on aligned rows."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import MultipleLocator

    industry = m["industries"]
    ordered, labels = figure_industries(m, ranking)
    rows = range(len(ordered))
    styles = (
        ("o", "#1F6380", "Legacy WIPO"),
        ("D", "#A95222", "Strict CNIPA"),
        ("^", "#206847", "WIPO GTIS"),
    )
    with plt.rc_context({"font.family": "DejaVu Sans", "font.size": 8, "ps.fonttype": 42}):
        fig, (left, overlap, counts) = plt.subplots(
            1, 3, sharey=True, figsize=(174 / 25.4, 6.0), layout="constrained",
            gridspec_kw={"width_ratios": (3.6, 2.25, 0.85)},
        )
        fig.get_layout_engine().set(w_pad=0.06, h_pad=0.06, wspace=0.07)
        for i, sector in enumerate(ordered):
            values = [industry[sector][d]["delta_pp"] for d in THREE]
            left.hlines(i, min(values), max(values), color="#9DAAB0", linewidth=0.85)
            main = ranking["industries"][sector]["main"]
            common = len(main["at_k"]["3"]["common_ids"])
            score = main["positive_overlap"]
            if score is None:
                overlap.text(2, i, "n/a", va="center")
            else:
                overlap.barh(i, 100 * score, height=0.49, color="#487C88")
            counts.text(0.5, i, str(common), ha="center", va="center")

        markers = [
            left.scatter([industry[s][d]["delta_pp"] for s in ordered],
                         [i + (j - 1) * 0.16 for i in rows], marker=marker, color=color,
                         label=label, s=23, edgecolors="white", linewidths=0.4, zorder=3)
            for j, (d, (marker, color, label)) in enumerate(zip(THREE, styles))
        ]
        left.axvline(0, color="#56636B", linewidth=0.75)
        left.set_yticks(list(rows), labels=[f"{s}  {name}" for s, name in zip(ordered, labels)])
        left.set_ylim(len(ordered) - 0.5, -0.5)
        left.tick_params(axis="y", length=0, labelsize=8)
        left.set_title("a", loc="left", fontweight="bold", fontsize=10)
        left.set_xlabel("Change in green filing share (pp)")
        left.xaxis.set_major_locator(MultipleLocator(2))

        overlap.set_title("b", loc="left", fontweight="bold", fontsize=10)
        overlap.set_xlabel("Positive contribution overlap (%)")
        overlap.set_xlim(0, 100)
        overlap.set_xticks([0, 25, 50, 75, 100])
        for ax in (left, overlap):
            ax.set_axisbelow(True)
            ax.grid(axis="x", color="#E2E7EA", linewidth=0.5)
            ax.spines[["top", "right", "left"]].set_visible(False)
            ax.spines["bottom"].set_color("#A5B0B6")
        overlap.tick_params(axis="y", left=False, labelleft=False)
        counts.set_xlim(0, 1)
        counts.set_title("Shared\ntop three", fontsize=8, pad=5)
        counts.set_axis_off()
        fig.legend(handles=markers, loc="outside upper center", ncols=3, frameon=False)
        try:
            save_figure(fig, FIG, FIG_VECTOR)
        finally:
            plt.close(fig)


def shared_window_counts(result):
    """Count identical firms across the classifications and compared windows."""
    main = result["main"]["at_k"]
    cuts = ("3", "1")
    pairwise = []
    for window in result["variants"]:
        if "rules" not in window:
            pairwise.append(None)
            continue
        pairwise.append(tuple(
            len(set(main[k]["common_ids"]) & set(window["at_k"][k]["common_ids"]))
            for k in cuts
        ))
    all_windows = None
    if result["supported_variants"] == len(pairwise):
        all_windows = tuple(len(result["common_all_supported"][k]) for k in cuts)
    return pairwise, all_windows


def plot_window_agreement(m, ranking):
    """Show where the same contributors persist as filing windows change."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch, Rectangle

    ordered, labels = figure_industries(m, ranking)
    industries = ranking["industries"]
    main_years = ranking["main_years"]
    windows = [window["years"] for window in industries[ordered[0]]["variants"]]
    if any([window["years"] for window in industries[s]["variants"]] != windows for s in ordered):
        raise ValueError("Expected the same ordered window comparisons for all industries")
    omitted = [tuple(next(iter(set(main) - set(short))) for main, short in zip(main_years, years))
               for years in windows]
    early_years = list(dict.fromkeys(early for early, _ in omitted))
    late_years = list(dict.fromkeys(late for _, late in omitted))
    if len(early_years) != 3 or len(late_years) != 3 or omitted != [
        (early, late) for early in early_years for late in late_years
    ]:
        raise ValueError("Figure expects all nine pairs of omitted years in early-year groups")

    columns = [i + (i // 3) * 0.15 for i in range(9)]
    all_column = columns[-1] + 1.4
    colors = ("#F6F4ED", "#DBEEE9", "#B2D9CF", "#84BEB1")
    unsupported_color = "#E6E8EB"
    ink = "#182D32"
    rows = []
    for sector in ordered:
        pairwise, all_windows = shared_window_counts(industries[sector])
        rows.append([*pairwise, all_windows])
    darkest_label = "3+" if any(value and value[0] > 3 for row in rows for value in row) else "3"

    with plt.rc_context({"font.family": "DejaVu Sans", "font.size": 8, "ps.fonttype": 42}):
        fig, ax = plt.subplots(figsize=(174 / 25.4, 5.25), layout="constrained")
        fig.get_layout_engine().set(w_pad=0.08, h_pad=0.08)
        for row, values in enumerate(rows):
            for col, value in zip([*columns, all_column], values):
                if value is None:
                    label, color, leader = "–", unsupported_color, 0
                else:
                    top_three, leader = value
                    label, color = str(top_three), colors[min(top_three, len(colors) - 1)]
                ax.add_patch(Rectangle((col - 0.46, row - 0.46), 0.92, 0.92,
                                       facecolor=color, edgecolor="none"))
                ax.text(col, row, label, ha="center", va="center", color=ink)
                if leader:
                    ax.plot(col + 0.25, row - 0.22, marker="o", markersize=2.6, color=ink)

        early_header, late_header = 1.073, 1.019
        for height, label in [(early_header, "Early year omitted"), (late_header, "Late year omitted")]:
            ax.text(-0.018, height, label, ha="right", va="bottom",
                    transform=ax.transAxes, color=ink)
        for start, year in zip(range(0, len(columns), 3), early_years):
            ax.text(columns[start + 1], early_header, str(year), ha="center", va="bottom",
                    transform=ax.get_xaxis_transform(), color=ink, fontweight="bold")
        for col, label in zip([*columns, all_column], [str(late) for _, late in omitted] + ["All windows"]):
            ax.text(col, late_header, label, ha="center", va="bottom",
                    transform=ax.get_xaxis_transform(), color=ink)
        ax.set_xticks([])
        ax.set_yticks(range(len(ordered)), labels=labels)
        ax.tick_params(axis="both", length=0, pad=5, colors=ink)
        ax.set_xlim(-0.52, all_column + 0.57)
        ax.set_ylim(len(ordered) - 0.48, -0.52)
        ax.spines[:].set_visible(False)
        fig.legend(handles=[
            Patch(facecolor="none", edgecolor="none", label="Shared top-three firms"),
            *(Patch(facecolor=color, label=label) for color, label in zip(colors, ("0", "1", "2", darkest_label))),
            Line2D([], [], marker="o", linestyle="none", markersize=3, color=ink,
                   label="Shared leading firm"),
            Patch(facecolor=unsupported_color, label="– Below sample threshold"),
        ], loc="outside lower center", ncols=7, frameon=False,
            handlelength=1.2, handletextpad=0.45, columnspacing=1.05)
        try:
            save_figure(fig, FIG2, FIG2_VECTOR)
        finally:
            plt.close(fig)


ENGLISH_FIRMS = {"600309":"Wanhua Chemical", "000157":"Zoomlion", "600031":"Sany Heavy Industry",
                 "000725":"BOE Technology", "300118":"Risen Energy", "000100":"TCL Technology"}
ENGLISH_INDUSTRIES = {
    "C14":"Food", "C15":"Beverages and refined tea", "C17":"Textiles", "C26":"Chemicals",
    "C27":"Pharmaceuticals", "C29":"Rubber and plastics", "C30":"Non-metallic mineral products",
    "C31":"Ferrous metals", "C32":"Non-ferrous metals", "C33":"Fabricated metal products",
    "C34":"General-purpose machinery", "C35":"Special-purpose machinery", "C36":"Motor vehicles",
    "C38":"Electrical machinery", "C39":"Electronics and communication equipment", "C40":"Instruments",
}


def sample_block(m, joint):
    p=m["pooled"]
    return f"""The sample covers {p['frame']:,} listed parent companies in {len(m['industries'])} manufacturing industries. The data have one record per firm in each window, for {2*p['frame']:,} firm–window observations. Of these firms, {p['continuing']:,} have classifiable filings in both windows, {p['disappearing']} in the early window only, {p['appearing']} in the late window only, and {p['neither']} in neither.

Of the {joint['distinct']:,} distinct matched applications, {joint['joint']:,} list more than one parent company in the sample.

**Table 1. Sample construction by filing window**

| Parent–application pairs | 2017–2019 | 2020–2022 | Total |
|---|---:|---:|---:|
| Matched invention filings | {p['apps0']:,} | {p['apps1']:,} | {p['apps0']+p['apps1']:,} |
| Without usable IPC codes | {p['apps0']-p['n0']:,} | {p['apps1']-p['n1']:,} | {p['apps0']+p['apps1']-p['n0']-p['n1']:,} |
| With usable IPC codes | {p['n0']:,} | {p['n1']:,} | {p['n0']+p['n1']:,} |

The pooled analysis includes all {len(m['industries'])} industries. For comparisons across individual industries, we require at least 100 classifiable filings in each window and at least 20 firms with classifiable filings in both. In total, {len(m['supported'])} industries meet these requirements."""


def pooled_block(m):
    p=m["pooled"]
    gains=[f"{p[d]['delta_pp']:.2f}" for d in THREE]
    lines = [
        f"With all industries combined, the green share rises by {gains[0]} percentage points under legacy WIPO, "
        f"{gains[1]} under strict CNIPA and {gains[2]} under WIPO GTIS. "
        "Under each rule, the largest part of the increase comes from changes in the green shares of firms that file in both windows. "
        "Changes in how much each firm files relative to other firms contribute more under strict CNIPA than under the other two rules.",
        "",
        "**Table 2. Filing shares, firm participation and decomposition**",
        "",
        "| Measure | Legacy WIPO | Strict CNIPA | WIPO GTIS |",
        "|---|---:|---:|---:|",
    ]
    fields=(
        ("Green share, 2017–2019 (%)","green_share0_pct"),
        ("Green share, 2020–2022 (%)","green_share1_pct"),
        ("Change (pp)","delta_pp"),("Within continuing firms (pp)","within_pp"),
        ("Filing weights of continuing firms (pp)","between_pp"),
        ("Later-only applicants (pp)","appear_pp"),("Earlier-only applicants (pp)","disappear_pp"),
    )
    for label,key in fields:
        line=[f"{p[d][key]:.2f}" if label.endswith("(%)") else sx(p[d][key]) for d in THREE]
        lines.append("| "+" | ".join((label,*line))+" |")
    rises=[f"{p[d]['common_up']:,}" for d in THREE]
    lines.append("| Continuing firms with a higher green share | "+" | ".join(rises)+" |")
    both=p["direction_matrix"][2][2]
    large=p["wipo"]["groups"]["baseline_large"]
    large_share=[f"{p[d]['groups']['baseline_large']['net_pp']/p[d]['delta_pp']:.1%}" for d in THREE]
    lines.extend((
        "",
        "We calculate changes from the unrounded shares. The four parts add up to the total change before rounding.",
        "",
        f"Under each rule, fewer than half of the {p['continuing']:,} continuing firms increase their own green share. "
        f"Under both legacy WIPO and strict CNIPA, {both} firms ({both/p['continuing']:.1%}) increase their green share. "
        f"The {large['firms']} firms in the high-volume group account for {large['n0']/p['n0']:.1%} of early-window classifiable filings. "
        f"They account for {large_share[0]} of the net increase under legacy WIPO, {large_share[1]} under strict CNIPA "
        f"and {large_share[2]} under WIPO GTIS. Because these firms account for so much filing activity, their contributions help "
        "explain how the pooled share can rise with fewer than half of continuing firms raising their own green share.",
    ))
    return "\n".join(lines)


def industry_block(robustness):
    counts=robustness["main_pattern_counts"]
    n=len(robustness["main"])
    mineral_changes = [v["delta_pp"] for v in robustness["main"]["C30"]["rules"].values()]
    return f"""The three classifications agree on both the direction of change and the leading firm in {counts['neither']} of the {n} industries. In the other {n - counts['neither']}, they differ on the direction, the leading firm, or both. Appendix A reports the results for each industry.

They agree on the direction alone in {counts['leader_only']} industries and on the leading firm alone in {counts['direction_only']}. Both judgments differ in {counts['both']} industries.

The size of the change can vary even when the direction and leading firm agree. In non-metallic mineral products, the three classifications identify the same leading firm and report increases in the green filing share ranging from {min(mineral_changes):.2f} to {max(mineral_changes):.2f} percentage points."""


def robustness_block(r,ranking):
    support=r["alternate_supported"]
    n=len(r["main"])
    same_signs=sum(all(r["alternate"][s]["rules"][d]["sign"]==r["main"][s]["rules"][d]["sign"] for d in THREE) for s in support)
    same_leaders=sum(all(r["alternate"][s]["rules"][d]["leader_ids"]==r["main"][s]["rules"][d]["leader_ids"] for d in THREE) for s in support)
    timing=ranking["timing_retention"]
    lines=[
        f"Of the {len(ranking['full_support'])} industries that meet the sample requirements in all nine shorter comparisons, "
        f"{len(ranking['full_support_common_top3'])} have at least one firm that ranks in the top three under every classification in the main and shorter comparisons. "
        f"In {len(ranking['full_support_common_leader'])} of these industries, the same firm leads under every classification "
        "in the main and all nine shorter comparisons.",
        "",
        "We also compare each shorter pair of windows with the main pair while keeping the classification fixed. "
        "Each of these comparisons covers one industry and one classification. "
        f"Of the {timing['comparisons']} comparisons that meet the sample requirements, {timing['kept_leader']} "
        f"({timing['kept_leader']/timing['comparisons']:.1%}) have the same leading firms as the main analysis. "
        f"The full top-three list keeps the same members in {timing['kept_top3']} comparisons ({timing['kept_top3']/timing['comparisons']:.1%}).",
        "",
        f"The comparison of 2017–2018 with 2021–2022 meets the sample requirements in {len(support)} of the {n} industries. "
        f"In {same_signs} of those industries, the direction of change stays the same under all three classifications. "
        f"The leading firms stay the same under all three in {same_leaders} industries.",
        "",
        "**Table 5. Industry changes and leading contributors in three illustrative industries**",
        "",
        "| Industry | Windows | Legacy WIPO | Strict CNIPA | WIPO GTIS |",
        "|---|---|---|---|---|",
    ]
    for sector,name in (("C26","Chemicals"),("C35","Special-purpose machinery"),("C39","Electronics")):
        for key,label in (("main","Main"),("alternate","Shorter")):
            row=r[key][sector]
            cells=[]
            for d,v in (row.get("rules") or {}).items():
                firms=", ".join(ENGLISH_FIRMS.get(f,f"stock code {f}") for f in v["leader_ids"]) or "No positive leader"
                margin=v["lead_margin_pp"]
                cells.append(f"{sx(v['delta_pp'])}, {firms}"+(f" ({margin:.2f})" if margin is not None else ""))
            lines.append("| "+" | ".join((name,label,*(cells or ["Below sample threshold"]*3)))+" |")
    overlap_spans = []
    for sector in ("C26", "C39"):
        scores = [row["positive_overlap"] for row in ranking["industries"][sector]["variants"]
                  if row.get("positive_overlap") is not None]
        overlap_spans.append(f"{min(scores):.1%} to {max(scores):.1%}")
    lines.extend((
        "",
        "Each cell reports the change in the industry's green filing share, followed by the leading firm. "
        "The number in parentheses is the gap between the two highest contributions. Changes and gaps are in percentage points.",
        "",
        f"Across these shorter comparisons, the overlap in positive contributions ranges from {overlap_spans[0]} in chemicals "
        f"and from {overlap_spans[1]} in electronics.",
    ))
    pairwise, all_windows = shared_window_counts(ranking["industries"]["C34"])
    comparisons = sum(value is not None for value in pairwise)
    shared = sum(value is not None and value[0] > 0 for value in pairwise)
    if all_windows is not None:
        persistence = (f"{all_windows[0]} firms remain in the common top three across all windows."
                       if all_windows[0] else "No firm remains in the common top three across all windows.")
        lines.extend((
            "",
            "Figure 3 separates overlap with the main comparison from overlap across all windows. In general-purpose machinery, "
            f"{shared} of {comparisons} shorter comparisons share at least one top-three firm with the main "
            f"comparison under all three classifications. {persistence}",
        ))
    return "\n".join(lines)


def ranking_block(results, reference):
    industries=results["industries"]
    n=len(industries)
    top3=results["baseline_overlap_counts"]["3"]
    benchmark = reference["summary"]
    common = benchmark["observed_also_on_reference"]
    observed_only = benchmark["observed_shared_memberships"] - common
    reference_only = benchmark["reference_shared_memberships"] - common
    reference_electronics = len(reference["industries"]["C39"]["common"]["3"])
    observed_electronics = len(industries["C39"]["main"]["at_k"]["3"]["common_ids"])
    electronics_result = (f"The observed lists share {observed_electronics}." if observed_electronics
                          else "The observed lists have no firm in common.")
    at_least_two_shared = sum(len(v["main"]["at_k"]["3"]["common_ids"]) >= 2 for v in industries.values())
    lines=[
        "At least one firm appears in all three top-three lists in "
        f"{top3['industries_with_common_firm']} of {n} industries using the observed green shares and in "
        f"{benchmark['common_top3']} of {n} using the filing-volume benchmark. "
        f"The full lists are identical in {top3['industries_same_set']} industry in the observed results and "
        f"in {benchmark['identical_top3']} in the benchmark. "
        f"In the observed results, {at_least_two_shared} industries have at least two shared firms.",
        "",
        "**Table 3. Agreement on major positive contributors**",
        "",
        "| Ranking cutoff | Industries with a firm shared by all three lists | Industries with identical membership |",
        "|---|---:|---:|",
    ]
    for k,row in results["baseline_overlap_counts"].items():
        lines.append(f"| Top {k} | {row['industries_with_common_firm']} / {n} | {row['industries_same_set']} / {n} |")
    score=results["main_positive_overlap_summary"]
    chem,elec=(industries[s] for s in ("C26","C39"))
    lines.extend((
        "",
        f"The median overlap in positive contributions is {score['median']:.1%} across the {score['defined']} industries. "
        f"It is {chem['main']['positive_overlap']:.1%} in chemicals and {elec['main']['positive_overlap']:.1%} in electronics. "
        "This measure also counts firms below the ranking cutoff.",
        "",
        f"The observed lists share {benchmark['observed_shared_memberships']} firm–industry pairs across the three rules, "
        f"and the benchmark lists share {benchmark['reference_shared_memberships']}. The two sets overlap in {common} pairs. "
        f"{observed_only} pairs appear only in the observed lists and {reference_only} only in the benchmark lists. "
        f"In electronics, the benchmark gives {reference_electronics} firms a place on all three shortlists. "
        f"{electronics_result} "
        "Section 5.5 traces part of the difference in the electronics rankings to one classification entry.",
    ))
    return "\n".join(lines)


def ranking_sensitivity_block(sensitivity, aliases):
    summary = sensitivity["summary"]
    main = summary["baseline"]
    labels = {
        "baseline": "Main results",
        "missing_non_green": "Missing IPC treated as non-green in both windows",
        "missing_early_green": "Missing IPC treated as green in the early window only",
        "missing_late_green": "Missing IPC treated as green in the late window only",
        "strict_early_unresolved_green": "Unresolved early IPC treated as green under strict CNIPA",
        "supplemental_names": "Supplemental applicant-name matches added",
    }
    rows = [
        "**Table 4. Sensitivity of industry directions and contributor rankings**", "",
        "| Scenario | Sign changed | First-place sets changed | Top-three sets changed | Industries with a shared firm | Original shared pairs retained |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for key, label in labels.items():
        data = summary[key]
        n = data["industry_rule_comparisons"]
        changed = [f"{data[f'changed_{field}']}/{n}" for field in ("direction", "first", "top3")]
        common = f"{data['industries_with_common_top3']}/{data['industries']}"
        retained = f"{data['retained_baseline_memberships']}/{main['common_memberships']}"
        rows.append("| " + " | ".join([label, *changed, common, retained]) + " |")
    missing = summary["missing_late_green"]
    added = summary["supplemental_names"]
    early, late = aliases["added_pairs"]
    retained_industries = min(row["industries_retaining_common_baseline_firm"] for row in summary.values())
    rows.extend((
        "",
        "The industry set stays fixed. The first three numeric columns compare the rules affected by the scenario. "
        "The last two compare all three rules. A shared firm is in the top three under every rule. Retention counts "
        "the original shared firm–industry pairs that remain shared.",
        "",
        f"Across the scenarios, each of the {retained_industries} industries with a shared firm in the main results retains "
        "at least one of its original shared firms. The full lists can still change. With all late missing IPC assigned "
        f"to green, {missing['changed_top3']} of {missing['industry_rule_comparisons']} top-three sets change, "
        f"and {missing['retained_baseline_memberships']} of {main['common_memberships']} original shared pairs remain. "
        f"Adding {early:,} early and {late:,} late name matches changes {added['changed_top3']} of "
        f"{added['industry_rule_comparisons']} top-three sets. All {added['changed_first']} first-place changes in that "
        "scenario occur in ferrous metals, the case examined in Section 5.2.",
    ))
    return "\n".join(rows)


def case_block(m, h10k):
    gap=m["case_evidence"]["C39"]
    boe=next(v for v in gap["largest_firms"] if v["firm"]=="000725")["gap_pp"]
    chem=m["industries"]["C26"]
    solar = h10k["solar_replacement"]
    leaders = h10k["ablated_leaders"]
    leader_sentence = " No firm has a positive contribution after removing the entry."
    if leaders:
        names = ", ".join(ENGLISH_FIRMS.get(firm, f"firm {firm}") for firm in leaders)
        original = h10k["original_leaders"]
        previous = ", ".join(ENGLISH_FIRMS.get(firm, f"firm {firm}") for firm in original)
        contribution = h10k["ablated_contributions_pp"][leaders[0]]
        if len(original) == len(leaders) == 1 and original != leaders:
            leader_sentence = (f" In this calculation, {names} replaces {previous} as the leading firm, with a contribution of "
                               f"{sx(contribution)} percentage points.")
        elif len(leaders) == 1:
            leader_sentence = f" {names} leads after removal ({sx(contribution)} percentage points)."
        else:
            leader_sentence = f" {names} share first place after removal ({sx(contribution)} percentage points each)."
    return (
        f"In electronics, BOE Technology accounts for {boe:.2f} of the {gap['gap_pp']:.2f} percentage-point difference "
        "between the legacy WIPO and strict CNIPA changes. The archived legacy inventory lists H10K under organic photovoltaics. "
        "The matching rule covers the whole subclass, which entered the IPC in 2023.01 (WIPO, 2023). "
        "These codes appear in the union across matched publication versions for earlier filings, including the "
        "display inventions 201980000331.6 and 202010878971.1. "
        f"The number of filings counted as green only because of this entry rises from {h10k['filings_dependent_on_clause'][0]:,} "
        f"to {h10k['filings_dependent_on_clause'][1]:,}. Removing that entry reduces the legacy increase from "
        f"{sx(h10k['original_change_pp'])} to {sx(h10k['ablated_change_pp'])} percentage points on the same filings."
        f"{leader_sentence} Replacing the broad entry with the narrower GTIS solar positions yields "
        f"{sx(solar['change_pp'])} percentage points and keeps "
        f"{', '.join(ENGLISH_FIRMS.get(firm, firm) for firm in solar['leaders'])} in first place.\n\n"
        f"In chemicals, legacy WIPO green filings rise from {chem['wipo']['green0']:,} to {chem['wipo']['green1']:,}. "
        f"Total classifiable filings grow faster, from {chem['n0']:,} to {chem['n1']:,}, so the legacy green share falls. "
        "The strict CNIPA measure captures more catalyst filings in IPC group B01J31/00, while the legacy measure captures "
        "some pesticide technologies through groups in A01N. The rules classify different parts of the industry's patent portfolio as green."
    )


def sector_appendix(model):
    lines=[
        "**Table 6. Industry changes and leading firms by classification**",
        "",
        "| 2016 industry | Legacy WIPO | Strict CNIPA | WIPO GTIS |",
        "|---|---:|---:|---:|",
    ]
    for sector in model["supported"]:
        row=model["industries"][sector]
        cells=[]
        for d in THREE:
            rule=row[d]
            codes=", ".join(rule["leading_ids"]) or "—"
            cells.append(f"{sx(rule['delta_pp'])} ({codes})")
        lines.append("| "+" | ".join((f"{sector} {ENGLISH_INDUSTRIES.get(sector,'')}".strip(),*cells))+" |")
    lines.extend(("", "This table uses the main applicant-name matches. Section 5.2 reports the effect of adding "
                     "filings under a verified former name in ferrous metals. "
                     "Cells show the change in the green filing share in percentage points and the "
                     "stock code of the leading positive contributor in parentheses. Ties are listed together."))
    return "\n".join(lines)


def manuscript_blocks(model,robustness,ranking,measurement):
    p=model["pooled"]
    n=len(model["supported"])
    three=ranking["baseline_overlap_counts"]["3"]
    benchmark=measurement["volume_reference"]["summary"]
    h10k = measurement["h10k_ablation"]
    ipc=measurement["ipc"]
    pooled=ipc["pooled"]
    scenarios=pooled["cnipa_unresolved_change_pp"]
    early, late = pooled["cnipa_unresolved_among_classifiable"]
    c39=ipc["C39"]["missing_ipc_change_bounds_pp"]["strict"]
    lower_bounds = [sx(pooled["missing_ipc_change_bounds_pp"][rule][0]) for rule in THREE]
    sensitivity = measurement["rank_sensitivity"]
    expanded = sensitivity["summary"]["supplemental_names"]
    return {
        "abstract":(
            f"In {three['industries_with_common_firm']} of the {n} Chinese manufacturing industries we compare, at least one firm "
            "ranks among the top three contributors under all three green patent classifications. A benchmark based on "
            f"firms' filing volumes finds a shared firm in {benchmark['common_top3']} of {n} industries. "
            f"The three full lists match in {three['industries_same_set']} industry in the observed results and "
            f"in {benchmark['identical_top3']} in the benchmark. "
            f"We study {p['frame']:,} listed Chinese manufacturers and compare 2017–2019 with 2020–2022. "
            f"We apply the three classifications to the same {p['n0']+p['n1']:,} matched pairs of parent firms and invention applications "
            "with usable patent codes. We rank firms by how much they contribute to the change in their industry's share of green filings. "
            f"Adding supplemental applicant-name matches changes {expanded['changed_top3']} of "
            f"{expanded['industry_rule_comparisons']} top-three lists without changing how many industries have a shared firm. "
            "In electronics, removing one broad rule changes who ranks first and reduces the estimated rise "
            f"in the green share from {h10k['original_change_pp']:.2f} to {h10k['ablated_change_pp']:.2f} percentage points. "
            "A shared shortlist can guide the choice of firms to examine. "
            "The classification entry and the applicant matches can determine who ranks first."
        ),
        "sample":sample_block(model,measurement["cohort_joint_applications"]),
        "pooled":pooled_block(model),
        "industry":industry_block(robustness),
        "ranking":ranking_block(ranking,measurement["volume_reference"]),
        "ranking_sensitivity":ranking_sensitivity_block(sensitivity, measurement["supplemental_name_scenario"]),
        "robustness":robustness_block(robustness,ranking),
        "cases":case_block(model,h10k),
        "ipc_note":(
            "We check the range of possible changes from missing IPC codes. We count all filings without usable codes as green "
            "in one window and none in the other, then reverse the assumption. Each window's denominator includes all its matched filings. "
            "Across all industries, the lower bounds stay above zero for all three classifications. "
            f"They are {lower_bounds[0]}, {lower_bounds[1]} and {lower_bounds[2]} percentage points, in the order shown in Table 2. "
            f"In electronics, the strict CNIPA estimate ranges from {sx(c39[0])} to {sx(c39[1])} percentage points. "
            f"A separate check covers {early:,} early and {late:,} late filings with unresolved IPC hierarchy links. "
            "These filings have usable IPC codes and no strict CNIPA match. The pooled strict CNIPA change becomes "
            f"{sx(scenarios['early_only'])} percentage points if we count these filings as green only in the early window, "
            f"and {sx(scenarios['late_only'])} if we do so only in the late window. These assignments show how unknown "
            "labels could affect the pooled result. Table 4 reports the rank changes under the missing-code assignments "
            "and the early strict CNIPA assignment."
        ),
        "sector_appendix":sector_appendix(model),
    }


def refresh(m,robustness,ranking,measurement):
    draft=DRAFT.read_text("utf8")
    for key,value in manuscript_blocks(m,robustness,ranking,measurement).items():
        first,last=f"<!-- computed:{key} -->",f"<!-- /computed:{key} -->"
        if draft.count(first)!=1 or draft.count(last)!=1:
            raise ValueError(f"Draft needs one {key} block")
        draft=re.sub(re.escape(first)+r".*?"+re.escape(last),lambda _:first+"\n"+value+"\n"+last,draft,flags=re.S)
    if DRAFT.read_text("utf8")!=draft:
        with staged(DRAFT) as dest:
            dest.write_text(draft,"utf8")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    mode=p.add_mutually_exclusive_group()
    mode.add_argument("--tables-only",action="store_true",help="Refresh the three tables only")
    mode.add_argument("--draft-only",action="store_true",help="Refresh computed passages only")
    mode.add_argument("--figure-only",nargs="?",const="all",
                      choices=("all","comparison","windows","1","2"),
                      help="Refresh results figures in PNG and EPS (legacy aliases: 1=comparison, 2=windows)")
    opts=p.parse_args()
    model=json.loads(MODEL.read_text("utf8"))
    robustness=json.loads(ROBUSTNESS.read_text("utf8"))
    if robustness["source_sha256"][MODEL.relative_to(ROOT).as_posix()]!=file_hash(MODEL):
        raise ValueError("Recompute analyze_portfolio_robustness.py for this main model first")
    if not opts.tables_only:
        ranking=json.loads(RANKING.read_text("utf8"))
        if any(ranking["source_sha256"][path.relative_to(ROOT).as_posix()]!=file_hash(path)
               for path in (MODEL,ROBUSTNESS)):
            raise ValueError("Recompute analyze_portfolio_ranking.py for these inputs first")
    if not (opts.tables_only or opts.figure_only):
        measurement=json.loads(MEASUREMENT.read_text("utf8"))
        if any(file_hash(ROOT / path)!=digest for path,digest in measurement["source_sha256"].items()):
            raise ValueError("Recompute audit_portfolio_measurement.py for these inputs first")
    if not (opts.draft_only or opts.figure_only):
        tables(model,robustness)
    if not (opts.tables_only or opts.draft_only):
        if opts.figure_only not in ("windows","2"):
            plot(model,ranking)
        if opts.figure_only not in ("comparison","1"):
            plot_window_agreement(model,ranking)
    if not (opts.tables_only or opts.figure_only):
        refresh(model,robustness,ranking,measurement)
    print("Updated linked manuscript blocks." if opts.draft_only else
          "Updated manuscript tables." if opts.tables_only else
          "Updated PNG and EPS figures." if opts.figure_only else
          "Updated tables, figures and linked manuscript blocks.")
