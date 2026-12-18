"""Локальный поиск по статьям регламента FIA."""
from contextlib import closing
from pathlib import Path
import re
import sqlite3

from fastapi import HTTPException

INDEX = Path(__file__).with_name("data") / "fia-2026.sqlite"
ARTICLE = re.compile(r"\b[A-F]\d+(?:\.\d+)+\b", re.I)

# Для лексического поиска по английскому оригиналу. Приоритеты — ссылки, не ответы.
TOPICS = [
    (r"пит[ -]?стоп|pit[ -]?stops?|слик|dry.weather|состав\w* шин|tyre compounds?",
     "mandatory specifications dry weather", ("B6.3.6",)),
    (r"\bшин|\bрезин|\btyres?\b|\btires?\b", "tyres", ()),
    (r"рекупер|recharg|энерги\w* за круг", "recharge", ("C5.2.10",)),
    (r"батаре|заряд|battery|state of charge", "state charge", ("C5.2.9",)),
    (r"поток\w* энергии топлива|fuel energy flow", "fuel energy flow", ("C5.2.3",)),
    (r"мощност|электромотор|ers[ -]?k|electrical power", "electrical power", ("C5.2.7","C5.2.8")),
    (r"обгон|overtake", "overtake", ("B7.2.1","C5.2.8")),
    (r"кол[её]сн\w* баз|wheelbase", "wheelbase", ("C2.3.3",)),
    (r"квалификац|qualifying", "qualifying", ("B2.4.2",)),
    (r"начисл\w* очк|очк\w* за|points awarded", "points awarded", ("A2.2.1","A2.2.2")),
    (r"машин\w* безопасности|safety car", "safety car", ()),
    (r"красн\w* флаг|red flag", "red flag", ()),
    (r"потолок бюджет|лимит расход|cost cap", "cost cap", ("D4.1.2","E2.3.1")),
    (r"аэродинамическ\w* труб|wind tunnel", "wind tunnel", ()),
    (r"топлив|fuel", "fuel", ()),
    (r"спринт|sprint", "sprint", ("B2.3.1",)),
]
STOP = set("the a an how can when does must what which on is are in to for by of from with do drivers "
           "driver race formula fia rules rule regulation regulations article during every per at use".split())


def is_rules(text):
    return bool(ARTICLE.search(text) or re.search(
        r"регламент|правил|стать[яиею]|обязател|требу[ею]т|разрешен|запрещ|рекуперац|"
        r"предел мощност|лимит энерг|recharge limit|power limit|cost cap|wind tunnel|"
        r"\bfia\b|\bregulations?\b|\brules?\b|mandatory|required|compulsory|allowed", text, re.I))


def search(question, season=2026, limit=3):
    years = set(re.findall(r"\b(?:19|20)\d\d\b", question))
    if season != 2026 or years - {"2026"}:
        return []
    try:
        with closing(sqlite3.connect(INDEX.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            return retrieve(db, question.lower(), limit)
    except sqlite3.Error:
        raise HTTPException(503, "Индекс FIA недоступен") from None


def retrieve(db, question, limit):
    refs = [r.upper() for r in ARTICLE.findall(question)]
    for ref, end in re.findall(r"\b([a-f]\d+\.\d+\.\d+)[–-](\d{1,3})\b", question):
        prefix, start = ref.upper().rsplit(".", 1)
        refs.extend(f"{prefix}.{n}" for n in range(int(start)+1, min(int(end), int(start)+6)+1))
    exact = bool(refs)
    terms = []
    if not exact:
        for pattern, keywords, priority in TOPICS:
            if re.search(pattern, question):
                refs.extend(priority)
                terms.extend(keywords.split())
        if not terms:
            terms = [w for w in re.findall(r"[a-z]{3,}", question) if w not in STOP][:6]
    columns = """SELECT ref, page, body, issue, date, url FROM articles
                 JOIN sources ON section=substr(ref,1,1) """
    rows = []
    more = []
    for ref in list(dict.fromkeys(refs))[:limit]:
        matches = list(db.execute(columns + "WHERE ref=? ORDER BY page, articles.rowid LIMIT 3", (ref,)))
        rows.extend(matches[:1])
        more.extend(matches[1:])
        if exact and ref.count(".") == 1:
            more.extend(db.execute(columns + "WHERE ref GLOB ? ORDER BY page, articles.rowid LIMIT 3", (ref+".*",)))
    rows.extend(more)
    if terms and len(rows) < limit:
        query = " AND ".join(f'"{term}"' for term in dict.fromkeys(terms))
        rows.extend(db.execute(columns + "WHERE articles MATCH ? ORDER BY rank LIMIT 8", (query,)))
    hits = []
    seen = set()
    for row in rows:
        key = row["ref"], row["page"], row["body"]
        if key in seen:
            continue
        seen.add(key)
        hits.append(dict(row, url=f"{row['url']}#page={row['page']}"))
        if len(hits) == limit:
            break
    return hits


def excerpts(hits):
    return [{"статья":h["ref"], "страница":h["page"], "текст FIA":h["body"]} for h in hits]


def valid_citations(content, hits):
    references = {v.upper() for v in ARTICLE.findall(content)}
    return bool(references) and references <= {h["ref"] for h in hits} and "://" not in content
