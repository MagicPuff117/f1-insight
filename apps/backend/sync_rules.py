"""Сборка локального индекса из зафиксированных PDF FIA, только при обновлении."""

import hashlib
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from pypdf import PdfReader

from .regulations import INDEX


DOCUMENTS = [
    ("a_general_provisions", "03", "2026-06-25", "6ce8c9420ddb8194e1b5ea8f678dbbdcb4bb2094780e636324b709ee70d276d6"),
    ("b_sporting", "09", "2026-10-01", "5e156f50f1ca529d43551f52e82f5f2872bdfbe088e96fab39b861f6b0704b85"),
    ("c_technical", "21", "2026-10-19", "698d14b6c3b340c3a2890096c5ae1e276d90f07f92e3558d625b41ff6dbef2ff"),
    ("d_financial_-_f1_teams", "08", "2026-10-01", "a130c221d590357fb9e1d97ea5d0b0a4cd698107c4d54c86f8d7358f00f8a0b6"),
    ("e_financial_-_pu_manufacturers", "07", "2026-10-19", "8364ebf074497ad12fb8bf1d7a8485f769be91fd2a01059965ae0f8247310869"),
    ("f_operational", "11", "2026-10-01", "382b1b5bdb495721c0e4339d89f7a4e0e16844686375082035cead8f12674266"),
]


def document(filename, digest):
    root = Path(".state/fia")
    root.mkdir(exist_ok=True, parents=True)
    path = root / filename
    url = "https://www.fia.com/system/files/documents/" + filename
    if path.exists():
        raw = path.read_bytes()
    else:
        response = httpx.get(url, timeout=30)
        response.raise_for_status()
        raw = response.content
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError(f"Изменилась редакция {filename}. Проверьте PDF перед обновлением.")
    if not path.exists():
        path.write_bytes(raw)
    return PdfReader(path), url


def fragments(pdf, section, issue):
    # По оглавлению каждой закреплённой редакции: без приложений, в т.ч. будущих изменений.
    first, last = {"A":(5,44), "B":(4,84), "C":(7,189), "D":(4,40), "E":(3,37), "F":(3,30)}[section]
    ref = None
    marker = re.compile(rf"^({section}\d+\.\d+(?:\.\d+)*)\s+(.+)")
    for number in range(first, last+1):
        body = pdf.pages[number-1].extract_text()
        if f"Issue {issue}" not in body:
            ref = None
            continue
        body = body.split(f"Issue {issue}", 1)[1]
        if section == "F":
            body = body.partition("Automobile")[2]
        lines = []
        for line in [*body.splitlines(), "END"]:
            line = " ".join(line.split())
            if line in ("", "0", section):
                continue
            match = marker.match(line)
            if match or line.startswith(("ARTICLE ", "APPENDIX ")) or line == "END":
                if ref and lines:
                    paragraph = " ".join(lines)
                    while len(paragraph) > 1400:
                        cut = paragraph.rfind(" ", 1050, 1400)
                        if cut < 0:
                            cut = 1400
                        yield ref, number, paragraph[:cut]
                        paragraph = paragraph[cut:].lstrip()
                    yield ref, number, paragraph
                lines = []
                if line == "END":
                    break
                ref = None
                if match and not re.search(r"\.{3,}", line):
                    ref, line = match.groups()
            if ref:
                lines.append(line)


def build():
    with TemporaryDirectory(dir=INDEX.parent) as tmp:
        target = Path(tmp) / INDEX.name
        with closing(sqlite3.connect(target)) as db, db:
            db.execute("CREATE TABLE sources(section TEXT PRIMARY KEY, issue TEXT, date TEXT, url TEXT)")
            db.execute("CREATE VIRTUAL TABLE articles USING fts5(ref, page UNINDEXED, body)")
            for part, issue, date, digest in DOCUMENTS:
                section = part[0].upper()
                filename = f"fia_2026_f1_regulations_-_section_{part}_-_iss_{issue}_-_{date}.pdf"
                pdf, url = document(filename, digest)
                rows = list(fragments(pdf, section, issue))
                if len(rows) < 20:
                    raise ValueError(f"Недостаточно статей: {section}")
                db.execute("INSERT INTO sources VALUES (?,?,?,?)", (section, issue, date, url))
                db.executemany("INSERT INTO articles VALUES (?,?,?)", rows)
                print(section, len(pdf.pages), len(rows), flush=True)
            for ref, phrase in [("B6.3.6","different specifications"), ("C5.2.7","350kW")]:
                if not db.execute("SELECT 1 FROM articles WHERE ref=? AND instr(body,?)", (ref,phrase)).fetchone():
                    raise ValueError(ref)
            db.execute("INSERT INTO articles(articles) VALUES('optimize')")
        target.replace(INDEX)


if __name__ == "__main__":
    build()
