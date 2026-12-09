"""Stage 1: rebuild the fixed 2016 frame and the applicant-name dictionary."""
from collections import defaultdict
from datetime import date
from io import BytesIO
import json
import re
import subprocess
import unicodedata

from openpyxl import load_workbook
import pandas as pd

from portfolio_paths import BASIC, CITATION, FINANCE, LISTINGS, NAMES, OWNER, PROFILES, staged

def normalize(value):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(value))).strip()

def split_names(value):
    return sorted({normalize(s) for s in re.split(r"[;；]", value) if normalize(s)})

def cohort():
    owner = pd.read_stata(OWNER, columns=["Stkcd","year","沪深A股","制造业","IndustryCode","IndustryName","ShortName","STPT"],
                          convert_categoricals=False)
    frame = owner.loc[owner.year.eq(2016) & owner["沪深A股"].eq(1) & owner["制造业"].eq(1)].set_index("Stkcd").sort_index()
    fin = pd.read_stata(FINANCE, columns=["Stkcd","StateType","Accper","IndustryCode1"], convert_categoricals=False)
    fin = fin[fin.StateType.eq("A") & pd.to_datetime(fin.Accper).eq("2016-12-31")].copy()
    fin.index = fin.Stkcd.astype(int).astype(str).str.zfill(6)
    fin = fin[fin.index.str.match("^[036]") & fin.IndustryCode1.str.fullmatch(r"C\d\d", na=False)]
    assert frame.index.is_unique and fin.index.is_unique and set(frame.index) == set(fin.index)
    assert (frame.IndustryCode == fin.IndustryCode1.reindex(frame.index)).all()
    listing = pd.read_excel(LISTINGS, sheet_name="注册地", usecols=["证券代码","上市年份","摘牌日期"])
    key = pd.to_numeric(listing["证券代码"], errors="coerce").dropna()
    listing = listing.loc[key.index].set_axis(key.astype(int).astype(str).str.zfill(6))
    assert listing.index.is_unique
    aligned = listing.reindex(frame.index)
    assert not (aligned["上市年份"] > 2016).any() and not (pd.to_datetime(aligned["摘牌日期"]) <= "2016-12-31").any()
    return frame

def archive_rows(path, columns):
    """Read only the required fields from the original vendor workbooks."""
    result = subprocess.run(["tar","-tf",str(path)], capture_output=True, check=True)
    members = [s for s in result.stdout.decode("utf8").splitlines() if s.endswith(".xlsx")]
    assert members
    for name in members:
        raw = subprocess.run(["tar","-xOf",str(path),name], capture_output=True, check=True).stdout
        book = load_workbook(BytesIO(raw), read_only=True, data_only=True)
        try:
            rows = book.worksheets[0].values
            header = list(next(rows))
            positions = [header.index(c) for c in columns]
            next(rows)  # vendor field descriptions
            for row in rows:
                yield tuple("" if row[i] is None else str(row[i]).strip() for i in positions)
        finally:
            book.close()

def stock(code):
    code = code.removesuffix(".0")
    return code.zfill(6) if code.isdigit() and len(code) <= 6 else ""

def pub(code):
    return re.sub(r"\s+", "", code).upper()

def build():
    frame = cohort()
    profiles = json.loads(PROFILES.read_text("utf8"))
    sources = defaultdict(set)
    for page in profiles["pages"]:
        for r in page["data"]:
            if r["SECUCODE"].endswith((".SH",".SZ")) and r["SECURITY_CODE"] in frame.index:
                assert r["LISTING_DATE"][:4] <= "2016" and len(split_names(r["ORG_NAME"])) == 1
                sources[r["SECURITY_CODE"],r["ORG_NAME"]].add("profile")
    assert {f for f,_ in sources} == set(frame.index)
    candidates = set()
    for code, day, publication in archive_rows(BASIC, ["Scode","Apgrdt","Cibygrnum"]):
        try:
            year = date.fromisoformat(day.replace("/","-").split(" ")[0]).year
        except ValueError:
            continue
        if stock(code) in frame.index and 2010 <= year <= 2015 and pub(publication):
            candidates.add((stock(code),pub(publication)))
    for code, publication, kind, name, invention in archive_rows(CITATION, ["Scode","Cibynum","Ftyp","Cibyapt","Tyinvet"]):
        firm = stock(code)
        if ((firm,pub(publication)) in candidates and kind == "上市公司本身"
                and invention == "独立发明" and len(split_names(name)) == 1):
            sources[firm,name].add("coded")
    owners = defaultdict(set)
    for firm,name in sources:
        owners[normalize(name)].add(firm)
    records = []
    for (firm,name), flags in sorted(sources.items()):
        norm = normalize(name)
        if len(owners[norm]) > 1 and (norm,firm) != ("上海电气集团股份有限公司","601727"):
            continue
        obs = frame.loc[firm]
        records.append((firm,obs.IndustryCode,obs.IndustryName,obs.ShortName,name,norm,
                        int("profile" in flags),int("coded" in flags)))
    out = pd.DataFrame(records, columns=["firm","industry","industry_name","name_2016","raw","norm","profile","coded"])
    assert set(out.loc[out.profile.eq(1),"firm"]) == set(frame.index)
    assert out.groupby("norm").firm.nunique().max() == 1
    with staged(NAMES) as dest:
        out.to_csv(dest,index=False,encoding="utf-8-sig")
    print(f"{len(frame)} issuers, {len(out)} applicant names")

if __name__ == "__main__":
    build()
