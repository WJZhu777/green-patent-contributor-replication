"""Locked WIPO IPC proxy, CNIPA fully covered clauses, and WIPO GTIS. No patent outcomes."""
import ast
import collections
from collections import defaultdict
from decimal import Decimal
from functools import lru_cache
import hashlib
import json
import re
import zipfile
import xml.etree.ElementTree as ET
from openpyxl import load_workbook
from portfolio_paths import GTIS, INVENTORY_JS, file_hash

HASHES = ["863ceb08b5be76f967f4d2bded99b55e7e44798e3a32d9e9e50b00d23f867ba7",
          "3475bc077c319e52c0069bb3d07e3ece451ba3f79e15843de24276cd1459ceee",
          "65398e3aae8e5ae4be573ebe8b8659d2de72e679c15db886d9b22a478d43850c"]
CODE = r"[A-H]\d{2}(?:[A-Z](?:\d+(?:/\d+)?)?)?"

SYMBOL = re.compile(r"[A-H](?:[0-9]{2}(?:[A-Z](?:[0-9]+/[0-9]+)?)?)?")

def flatten(nodes: list, parents: tuple = ()) -> list[dict]:
    rows = []
    for node in nodes:
        title = node.get("title", "")
        ipc = node.get("data", {}).get("IPC", "").strip()
        if ipc:
            rows.append({"key": node["key"], "topic": " > ".join(parents + (title,)),
                         "ipc_expression": ipc})
        rows.extend(flatten(node.get("children", []), parents + (title,)))
    return rows

class Inventory:
    """Explicit IPC-place proxy: classes, main groups and subgroup intervals.

    /00 covers its main group. A named subgroup matches its decimal-symbol
    extension; interval upper endpoints include their symbol extensions.
    This lexical implementation is recorded, not called semantic validation.
    """
    def __init__(self, entries: list[dict], *, subgroup_ancestors=None):
        # An optional IPC tree changes only individually listed subgroups.
        # Symbols absent from the tree keep the baseline prefix treatment.
        self.subgroup_ancestors = subgroup_ancestors
        self.prefixes = set()
        self.rules = collections.defaultdict(list)
        self.rows = []
        for entry in entries:
            text = entry["ipc_expression"]
            matches = list(re.finditer(r"([A-H]\d{2}[A-Z]?)\s*", text))
            if not matches:
                raise ValueError(f"Unparsed inventory entry: {text}")
            for pos, match in enumerate(matches):
                subclass = match.group(1)
                rest = text[match.end():matches[pos + 1].start() if pos + 1 < len(matches) else len(text)]
                groups = re.findall(r"(\d+)/(\d+)(?:\s*-\s*(\d+)/(\d+))?", rest)
                if not groups:
                    if rest.strip(" .,"):
                        raise ValueError(f"Unparsed IPC expression tail: {rest}")
                    self.prefixes.add(subclass)
                    self.rows.append((entry["key"], subclass, "whole_class_or_subclass"))
                for main, sub, endmain, endsub in groups:
                    if endmain:
                        lo = (int(main), Decimal("0." + sub))
                        hi = ((int(endmain) + 1, Decimal(0)) if endsub == "00" else
                              (int(endmain), Decimal("0." + endsub) + Decimal(10) ** (-len(endsub))))
                        self.rules[subclass].append(("range", lo, hi))
                        expression = f"{subclass}{main}/{sub}-{endmain}/{endsub}"
                    else:
                        self.rules[subclass].append(("main" if sub == "00" else "sub", int(main), sub))
                        expression = f"{subclass}{main}/{sub}"
                    self.rows.append((entry["key"], expression, "ipc_place_proxy"))

    def classify(self, value: str) -> tuple[int, int, int]:
        symbols = re.findall(r"([A-H]\d{2}[A-Z])\s*(\d+)\s*/\s*(\d+)", value.upper())
        if not symbols:
            return 0, 0, 0
        broad = False
        for subclass, main, sub in symbols:
            if any(subclass.startswith(p) for p in self.prefixes):
                broad = True
            point = (int(main), Decimal("0." + sub))
            ancestors = (self.subgroup_ancestors.get(f"{subclass}{int(main)}/{sub}")
                         if self.subgroup_ancestors is not None else None)
            for kind, first, last in self.rules.get(subclass, []):
                if ((kind == "main" and int(main) == first)
                    or (kind == "sub" and int(main) == first and
                        (sub.startswith(last) if ancestors is None else
                         f"{subclass}{first}/{last}" in ancestors))
                    or (kind == "range" and first <= point < last)):
                    return 1, 1, 0
        return int(broad), 1, int(broad)

def read_rules(pdf):
    import pdfplumber
    with pdfplumber.open(pdf) as doc:
        text = ""
        # Section VI, right column only. Physical page breaks can split an IPC.
        for pg in doc.pages[3:16]:
            tab, = pg.find_tables()
            left, top, right, bottom = tab.bbox
            assert abs(right-250.9)<1
            text += pg.crop((right+.2,top,pg.width,bottom)).extract_text(x_tolerance=1)
    text = re.sub(r"\s+","",text).replace("国际专利分类","").replace("，",",").replace("；",",")
    segments = re.split(r"(全部涉及|部分涉及)[：:]",text)
    assert segments[0] == ""
    rules = {"全部涉及":set(),"部分涉及":set()}
    expr = re.compile(rf"({CODE})(?:NOT:?({CODE}(?:(?:,|OR){CODE})*))?")
    for kind,group in zip(segments[1::2],segments[2::2]):
        # This is the sole range. The end symbol is a child of the start.
        group = group.replace("B63H19/02-04","B63H19/02,B63H19/04")
        for token in re.split(r",(?![^()]*\))",group.strip(",")):
            clean = token.replace("(","").replace(")","")
            match = expr.fullmatch(clean)
            if match is None:
                raise ValueError(f"Unparsed CNIPA expression {token!r}")
            inc,exc = match.groups()
            rules[kind].add((inc,tuple(re.split(r",|OR",exc)) if exc else ()))
    return rules


def canon(raw):
    if len(raw)<=4:
        return raw
    sub = raw[8:].rstrip("0")
    return f"{raw[:4]}{int(raw[4:8])}/{sub.ljust(2,'0')}"


def ancestry(path):
    parents = {}
    with zipfile.ZipFile(path) as z:
        name, = [n for n in z.namelist() if n.startswith("EN_") and n.endswith(".xml")]
        root = ET.fromstring(z.read(name))
    def visit(node, chain):
        kind = node.get("kind","")
        if kind in ("s","c","u","m") or kind.isdigit():
            val = canon(node.attrib["symbol"])
            chain = chain + (val,)
            parents[val] = frozenset(chain)
        for child in node:
            if child.tag.endswith("}ipcEntry"):
                visit(child,chain)
    visit(root,())
    assert "A01B1/02" in parents["A01B1/04"]
    assert "B63H19/02" in parents["B63H19/04"]
    return parents


def rule_key(v):
    if re.fullmatch(r"[A-H]\d{2}[A-Z]\d+",v):
        return v+"/00"
    return v


def classifier(pdf,scheme,history,*,with_strict_trace=False):
    for path,digest in zip((pdf,scheme,history),HASHES):
        assert hashlib.sha256(path.read_bytes()).hexdigest() == digest, path
    rules = read_rules(pdf)
    current, historical = ancestry(scheme),ancestry(history)
    indexed = defaultdict(list)
    for kind,entries in rules.items():
        for inc,exc in entries:
            indexed[rule_key(inc)].append((kind, frozenset(rule_key(v) for v in exc)))
    lookup = set(indexed)
    lookup.update(k for entries in indexed.values() for _,ex in entries for k in ex)
    @lru_cache(maxsize=None)
    def places(code):
        places = current.get(code) or historical.get(code)
        missing = places is None
        if missing:
            # Recover only literal and unambiguous section/class/subclass/main group.
            places = {code,code[0],code[:3],code[:4],code.split("/")[0]+"/00"}
        return lookup.intersection(places),missing
    @lru_cache(maxsize=100000)
    def flags(ipc):
        found = set()
        missing = False
        for code in ipc.split(";") if ipc else ():
            hits,unknown = places(code)
            found.update(hits)
            missing |= unknown
        full = partial = False
        for inc in found:
            for kind,exc in indexed.get(inc,()):
                if exc.isdisjoint(found):
                    full |= kind=="全部涉及"
                    partial |= kind=="部分涉及"
        return int(full),int(partial and not full),int(missing and not full)
    assert flags("C02F1/52")[:2] == (1,0)
    assert flags("G06Q40/00")[:2] == (0,1)
    assert flags("") == (0,0,0)
    print("Unique inclusion/exclusion clauses:",{k:len(v) for k,v in rules.items()})
    if not with_strict_trace:
        return flags

    def strict_trace(ipc):
        # Exclusions operate on the complete application's code set, even when
        # identifying the individual symbols responsible for the positive hit.
        code_places = {c:places(c)[0] for c in ipc.split(";") if c}
        found = set().union(*code_places.values())
        eligible = {p for p in found for kind,exc in indexed.get(p,())
                    if kind=="全部涉及" and exc.isdisjoint(found)}
        return {c:sorted(hits & eligible) for c,hits in code_places.items() if hits & eligible}
    return flags,strict_trace

def gtis_rules():
    assert file_hash(GTIS) == "52f85b3b9afb4fd31348242b558f97a69a04d34c31b50e7524a548ff54bf889f"
    book = load_workbook(GTIS, read_only=True, data_only=True)
    try:
        sheet, = book.worksheets
        assert sheet["A3"].value == "Version 08/2026"
        assert "only to the specific subgroup listed" in sheet["A2"].value
        rows = list(sheet.iter_rows(min_row=7, max_row=42, max_col=4, values_only=True))
    finally:
        book.close()
    assert len({r[2] for r in rows}) == 36 and len({r[0] for r in rows if r[0]}) == 5
    positions = [raw.replace(" ", "") for *_, codes in rows for raw in codes.split(",")]
    assert all(SYMBOL.fullmatch(p) for p in positions)
    rules = set(positions)
    assert len(positions) == 771 and len(rules) == 739

    @lru_cache(maxsize=None)
    def matches(symbol):
        # Workbook note A2: named subgroups are exact, main groups and
        # higher places include descendants. Never expand a subgroup by prefix.
        main = symbol.partition("/")[0] + "/00"
        return not rules.isdisjoint((symbol, main, symbol[:4], symbol[:3], symbol[:1]))

    assert matches("H10K30/50") and matches("H10K39/12")
    assert not matches("H10K50/00") and not matches("H10K39/121")
    assert matches("F03D1/06")
    return matches

def legacy_entries():
    script = INVENTORY_JS.read_text("utf8")
    match = re.search(r"Ege=JSON\.parse\(('(?:\\.|[^'\\])*')\)", script)
    if not match:
        raise ValueError("Missing WIPO IPC inventory")
    return flatten(json.loads(ast.literal_eval(match.group(1))))
