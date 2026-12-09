"""Stage 2: recover 2017–22 parent/applications, including supplemental names, in one CSV scan."""
import csv
import gzip
import hashlib
import io
import re
import subprocess
from functools import lru_cache
from portfolio_paths import APPLICATIONS, NAMES, PATENTS, staged
from build_portfolio_names import split_names

def prefix_fields(line, count=17):
    """Parse only complete metadata fields, before potentially multiline abstracts.

    A physical line interrupted inside these fields is unresolved, never repaired
    or silently assigned. A complete prefix can precede an unfinished abstract.
    """
    values, value = [], []
    quoted, field_start, after_quote = False, True, False
    i = 0
    while i < len(line):
        c = line[i]
        if quoted:
            if c == '"':
                if i + 1 < len(line) and line[i + 1] == '"':
                    value.append('"')
                    i += 1
                else:
                    quoted, after_quote = False, True
            else:
                value.append(c)
        elif c == ",":
            values.append("".join(value))
            if len(values) == count:
                return values
            value, field_start, after_quote = [], True, False
        elif c in "\r\n":
            return None
        elif c == '"' and field_start:
            quoted, field_start = True, False
        elif after_quote:
            return None
        elif c == '"':
            return None
        else:
            value.append(c)
            field_start = False
        i += 1
    return None

@lru_cache(maxsize=150000)
def symbols(ipc):
    return frozenset(f"{c}{int(m)}/{s}" for c,m,s in
                     re.findall(r"([A-H]\d{2}[A-Z])\s*(\d+)\s*/\s*(\d+)", ipc.upper()))

def source_identity():
    stat = PATENTS.stat()
    with PATENTS.open("rb") as src:
        head = hashlib.sha256(src.read(1048576)).hexdigest()
        src.seek(-1048576, 2)
        tail = hashlib.sha256(src.read()).hexdigest()
    assert (stat.st_size, head, tail) == (98619103486,
        "38751486129fc8f0390d3dc8ee62ff5df87623221596578ecace864c8aa61545",
        "142dc2be383f00b027226dd0e2ed9584b28b76352e042b34e17333425a74c066")
    return stat.st_size, stat.st_mtime_ns

def build():
    before = source_identity()
    with NAMES.open(encoding="utf-8-sig",newline="") as f:
        names = list(csv.DictReader(f))
    ids = {r["norm"]:r["firm"] for r in names}
    primary = {r["norm"] for r in names if r["profile"] == "1"}
    patterns = set(ids) | {r["raw"] for r in names} | {s.replace("(","（").replace(")","）") for s in ids}
    with PATENTS.open(encoding="utf-8-sig",newline="") as f:
        hdr = next(csv.reader(f))
        assert hdr[2]=="申请人" and hdr[8:11]==["申请号","申请日","申请年份"] and hdr[17:19]==["IPC分类号","IPC主分类号"]
    records = {}
    cmd = ["rg","-b","--no-heading","--no-filename","--color","never","--text","--no-mmap","-F","-f","-",str(PATENTS)]
    proc = subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE)
    try:
        proc.stdin.write(("\n".join(sorted(patterns))+"\n").encode("utf8"))
        proc.stdin.close()
        for line in proc.stdout:
            pos,_,body = line.partition(b":")
            try:
                row = prefix_fields(body.decode("utf8"),19)
            except UnicodeDecodeError:
                continue
            if row is None or "发明" not in row[1] or "实用" in row[1] or "外观" in row[1]:
                continue
            if row[10] not in ("2017","2018","2019","2020","2021","2022"):
                continue
            found = [n for n in split_names(row[2]) if n in ids]
            app = re.sub("[^0-9A-Z]","",row[8].upper()).removeprefix("CN")
            if not found or not re.fullmatch(r"\d{12}[0-9X]",app):
                continue
            ipc = symbols(row[17]+";"+row[18])
            for name in found:
                firm = ids[name]
                r = records.setdefault((firm,app),[row[10],0,int(pos),set()])
                assert r[0]==row[10]
                r[1] |= int(name in primary)
                r[3].update(ipc)
        if proc.wait() != 0 or source_identity()!=before:
            raise RuntimeError("Source scan incomplete or input changed")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    with staged(APPLICATIONS) as path, path.open("wb") as sink, gzip.GzipFile(
            filename="",mode="wb",fileobj=sink,mtime=0) as gz, io.TextIOWrapper(gz,encoding="utf8",newline="") as out:
        writer = csv.writer(out)
        writer.writerow(["firm","app","year","profile","offset","ipc"])
        for (firm,app),(year,profile,pos,ipc) in sorted(records.items()):
            writer.writerow([firm,app,year,profile,pos,";".join(sorted(ipc))])
    print(len(records),"issuer/applications including supplemental names")

if __name__ == "__main__":
    build()
