"""Роли на финише сезона. Перестановки после финала отмечены отдельно."""
BASE = "https://www.formula1.com/en/latest/article/"
OVERVIEW = BASE + "who-are-the-2026-team-principals.2Jrw5LEJbEoX2gM5OtFL8K"
DEALS = BASE + "f1-team-boss-deals-from-toto-wolff-to-adrian-newey-who-is-leading-each-squad-into-the-future.14DTX39qPTDznSTSKkjTvp"
LEADERS = {
    "mercedes": ("Toto Wolff", "CEO команды · Toto Wolff"),
    "ferrari": ("Frédéric Vasseur", "Председатель Ferrari · John Elkann"),
    "mclaren": ("Andrea Stella", "CEO McLaren Racing · Zak Brown"),
    "red_bull": ("Laurent Mekies", "CEO команды · Laurent Mekies"),
    "williams": ("James Vowles", "Владелец · Dorilton Capital"),
    "rb": ("Alan Permane", ""),
    "haas": ("Ayao Komatsu", "Основатель и владелец · Gene Haas"),
    "alpine": ("Flavio Briatore (обязанности руководителя)", "Управляющий директор · Steve Nielsen"),
    "sauber": ("Jonathan Wheatley", "Руководитель проекта Audi F1 · Mattia Binotto"),
    "audi": ("Mattia Binotto", "Гоночный директор · Allan McNish"),
    "cadillac": ("Marcin Budkowski", "CEO команды · Dan Towriss")
}
UPDATES = {
    "ferrari": ("14 декабря 2026 года Вассёр ушёл. Временно за команду отвечает CEO Ferrari Бенедетто Винья.",
                "ferrari-announce-shock-resignation-of-fred-vasseur-as-team-principal.6sDbGd3CnEIpptINL4jMUw"),
    "aston_martin": ("С 1 января 2027 года руководителем объявлен Джонатан Уитли. Ньюи сосредоточится на технической работе.",
                     "aston-martin-announce-wheatley-as-new-team-principal-in-managerial-reshuffle.6H2o0obz0nexXWW5aSGsZV"),
    "cadillac": ("В августе Будковски сменил Грэма Лоудона.",
                 "cadillac-announce-marcin-budkowski-as-new-team-principal.1ND2UAvC4XAHuztr8zVq2o"),
}


def leadership(year, team):
    if year not in (2025, 2026):
        return None
    if team == "aston_martin":
        principal = "Andy Cowell" if year == 2025 else "Adrian Newey"
        other = "Исполнительный председатель · Lawrence Stroll"
    elif team in LEADERS:
        principal, other = LEADERS[team]
    else:
        return None
    if team == "rb" and year == 2026:
        other = "Со-CEO по спорту · Alan Permane"
    note, url = UPDATES.get(team, ("", "")) if year == 2026 else ("", "")
    role, _, name = other.partition(" · ")
    titles = {"CEO команды":"Team CEO", "Председатель Ferrari":"Ferrari chairman",
              "Владелец":"Owner","Основатель и владелец":"Founder and owner",
              "Управляющий директор":"Managing director","Руководитель проекта Audi F1":"Head of Audi F1",
              "Гоночный директор":"Racing director","Исполнительный председатель":"Executive chairman",
              "Со-CEO по спорту":"Sporting co-CEO"}
    updates = {"ferrari":"Vasseur left on 14 December 2026. Ferrari CEO Benedetto Vigna took interim responsibility.",
               "aston_martin":"Jonathan Wheatley takes over on 1 January 2027. Newey will focus on technical work.",
               "cadillac":"Budkowski replaced Graeme Lowdon in August."}
    return dict(principal=principal, other=other, note=note,
                otherEn=f"{titles.get(role,role)} · {name}" if name else "", noteEn=updates.get(team,"") if note else "",
                source=BASE + url if url else DEALS if team == "mclaren" else OVERVIEW)
