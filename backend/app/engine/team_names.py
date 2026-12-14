"""Team names across the data sources: the one place that normalises and canonicalises them.

- `norm_key`: the comparison key every resolver uses (accent-free, lower-case, "&" -> "and", "St." -> "saint").
- `canonical_club_name`: ESPN / OpenFootball / StatsBomb club spellings -> football-data.co.uk names.
- `strip_affixes` / `club_name_tokens`: the club matchers' fall-backs ("FC Porto" -> "porto").
- `cup_only_club_key`: the key of a club rated from European cup results only ("Slavia Prague" -> "slavia praha").
- `NATIONAL_TEAM_ALIASES`: national-team spellings -> the full-international results dataset's names.

The club and national-team indexes (`club_ratings.ClubRatingsIndex.resolve`, `international_ratings.
InternationalRatingsIndex.resolve`) resolve a name against the teams they know with these rules; the fitted priors
depend on them, so changing a rule changes which clubs the calibration rates.
"""

from __future__ import annotations

import re
import unicodedata


def strip_accents(text: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch))


def norm_key(name: str) -> str:
    s = strip_accents(str(name or "")).lower().replace("\u2019", "'").replace("`", "'").replace("&", " and ")
    s = re.sub(r"\bst\.?\s+", "saint ", s)
    return " ".join(s.split())


# Keys are normalized with `norm_key` (accent-free, lower-case, "&" -> "and", "St." -> "saint").
NATIONAL_TEAM_ALIASES: dict[str, str] = {
    "cape verde islands": "Cape Verde",
    "cabo verde": "Cape Verde",
    "congo dr": "DR Congo",
    "dr congo": "DR Congo",
    "d. r. congo": "DR Congo",
    "democratic republic of the congo": "DR Congo",
    "congo republic": "Congo",
    "republic of the congo": "Congo",
    "cote d'ivoire": "Ivory Coast",
    "cote divoire": "Ivory Coast",
    "turkiye": "Turkey",
    "usa": "United States",
    "united states of america": "United States",
    "korea republic": "South Korea",
    "republic of korea": "South Korea",
    "s. korea": "South Korea",
    "korea dpr": "North Korea",
    "dpr korea": "North Korea",
    "n. korea": "North Korea",
    "ir iran": "Iran",
    "czechia": "Czech Republic",
    "czech rep.": "Czech Republic",
    "china pr": "China",
    "ireland": "Republic of Ireland",
    "rep. of ireland": "Republic of Ireland",
    "republic of ireland": "Republic of Ireland",
    "n. ireland": "Northern Ireland",
    "bosnia-herzegovina": "Bosnia and Herzegovina",
    "bosnia-herz.": "Bosnia and Herzegovina",
    "bosnia": "Bosnia and Herzegovina",
    "macedonia": "North Macedonia",
    "fyr macedonia": "North Macedonia",
    "n. macedonia": "North Macedonia",
    "chinese taipei": "Taiwan",
    "brunei darussalam": "Brunei",
    "swaziland": "Eswatini",
    "the gambia": "Gambia",
    "guinea bissau": "Guinea-Bissau",
    "eq. guinea": "Equatorial Guinea",
    "east timor": "Timor-Leste",
    "us virgin islands": "United States Virgin Islands",
    "kyrgyz republic": "Kyrgyzstan",
    "uae": "United Arab Emirates",
    "holland": "Netherlands",
    "viet nam": "Vietnam",
    "lao pdr": "Laos",
    "hong kong, china": "Hong Kong",
    "saudi": "Saudi Arabia",
    "bosnia and herz.": "Bosnia and Herzegovina",
}


# Canonical Big-5 club name dictionary normalizing ESPN, OpenFootball, and StatsBomb spellings
DEFAULT_TEAM_MAP: dict[str, str] = {
    # Premier League (en.1)
    "Arsenal FC": "Arsenal",
    "Aston Villa FC": "Aston Villa",
    "AFC Bournemouth": "Bournemouth",
    "Brentford FC": "Brentford",
    "Brighton & Hove Albion": "Brighton",
    "Brighton & Hove Albion FC": "Brighton",
    "Brighton and Hove Albion": "Brighton",
    "Burnley FC": "Burnley",
    "Cardiff City": "Cardiff",
    "Chelsea FC": "Chelsea",
    "Coventry City": "Coventry",
    "Crystal Palace FC": "Crystal Palace",
    "Everton FC": "Everton",
    "Fulham FC": "Fulham",
    "Huddersfield Town": "Huddersfield",
    "Hull City": "Hull",
    "Ipswich Town": "Ipswich",
    "Ipswich Town FC": "Ipswich",
    "Leeds United": "Leeds",
    "Leeds United FC": "Leeds",
    "Leicester City": "Leicester",
    "Leicester City FC": "Leicester",
    "Liverpool FC": "Liverpool",
    "Luton Town": "Luton",
    "Manchester City": "Man City",
    "Manchester City FC": "Man City",
    "Manchester United": "Man United",
    "Manchester United FC": "Man United",
    "Man Utd": "Man United",
    "Manchester Utd": "Man United",
    "Newcastle United": "Newcastle",
    "Newcastle United FC": "Newcastle",
    "Norwich City": "Norwich",
    "Nottingham Forest": "Nott'm Forest",
    "Nottingham Forest FC": "Nott'm Forest",
    "Nottm Forest": "Nott'm Forest",
    "Sheffield Utd": "Sheffield United",
    "Sheffield United FC": "Sheffield United",
    "Southampton FC": "Southampton",
    "Stoke City": "Stoke",
    "Sunderland AFC": "Sunderland",
    "Swansea City": "Swansea",
    "Tottenham Hotspur": "Tottenham",
    "Tottenham Hotspur FC": "Tottenham",
    "Spurs": "Tottenham",
    "West Bromwich Albion": "West Brom",
    "West Ham United": "West Ham",
    "West Ham United FC": "West Ham",
    "Wolverhampton Wanderers": "Wolves",
    "Wolverhampton Wanderers FC": "Wolves",
    "Wolverhampton": "Wolves",
    # 1. Bundesliga (de.1)
    "FC Bayern Munich": "Bayern Munich",
    "FC Bayern München": "Bayern Munich",
    "Bayern München": "Bayern Munich",
    "Bayern Munchen": "Bayern Munich",
    "FC Bayern Munchen": "Bayern Munich",
    "Borussia Dortmund": "Dortmund",
    "BV Borussia 09 Dortmund": "Dortmund",
    "Bayer Leverkusen": "Leverkusen",
    "Bayer 04 Leverkusen": "Leverkusen",
    "Borussia Monchengladbach": "M'gladbach",
    "Borussia Mönchengladbach": "M'gladbach",
    "Borussia M'gladbach": "M'gladbach",
    "Monchengladbach": "M'gladbach",
    "Eintracht Frankfurt": "Ein Frankfurt",
    "1. FC Koln": "FC Koln",
    "1. FC Köln": "FC Koln",
    "FC Köln": "FC Koln",
    "Cologne": "FC Koln",
    "Mainz 05": "Mainz",
    "1. FSV Mainz 05": "Mainz",
    "TSG Hoffenheim": "Hoffenheim",
    "TSG 1899 Hoffenheim": "Hoffenheim",
    "VfB Stuttgart": "Stuttgart",
    "VfL Wolfsburg": "Wolfsburg",
    "VfL Bochum": "Bochum",
    "VfL Bochum 1848": "Bochum",
    "SC Freiburg": "Freiburg",
    "FC Augsburg": "Augsburg",
    "Hertha BSC": "Hertha",
    "Hertha Berlin": "Hertha",
    "Arminia Bielefeld": "Bielefeld",
    "SV Darmstadt 98": "Darmstadt",
    "1. FC Heidenheim": "Heidenheim",
    "1. FC Heidenheim 1846": "Heidenheim",
    "1. FC Union Berlin": "Union Berlin",
    "FC St. Pauli": "St Pauli",
    "FC St. Pauli 1910": "St Pauli",
    "Hamburger SV": "Hamburg",
    "Hannover 96": "Hannover",
    "Holstein Kiel": "Holstein Kiel",
    "SV Werder Bremen": "Werder Bremen",
    "FC Schalke 04": "Schalke 04",
    "Schalke": "Schalke 04",
    "RB Leipzig": "RB Leipzig",
    "RasenBallsport Leipzig": "RB Leipzig",
    # Ligue 1 (fr.1)
    "Paris Saint-Germain": "Paris SG",
    "Paris Saint-Germain FC": "Paris SG",
    "Paris Saint Germain": "Paris SG",
    "PSG": "Paris SG",
    "Olympique Lyonnais": "Lyon",
    "Olympique Marseille": "Marseille",
    "Olympique de Marseille": "Marseille",
    "AS Monaco": "Monaco",
    "AS Monaco FC": "Monaco",
    "AS Saint-Etienne": "St Etienne",
    "AS Saint-Étienne": "St Etienne",
    "Saint-Etienne": "St Etienne",
    "Saint-Étienne": "St Etienne",
    "Stade Rennais": "Rennes",
    "Stade Rennais FC 1901": "Rennes",
    "Stade de Reims": "Reims",
    "Stade Brestois 29": "Brest",
    "RC Lens": "Lens",
    "Racing Club de Lens": "Lens",
    "LOSC Lille": "Lille",
    "Lille OSC": "Lille",
    "OGC Nice": "Nice",
    "FC Nantes": "Nantes",
    "Montpellier HSC": "Montpellier",
    "RC Strasbourg": "Strasbourg",
    "RC Strasbourg Alsace": "Strasbourg",
    "Strasbourg Alsace": "Strasbourg",
    "Toulouse FC": "Toulouse",
    "FC Lorient": "Lorient",
    "FC Metz": "Metz",
    "Clermont Foot": "Clermont",
    "AJ Auxerre": "Auxerre",
    "Angers SCO": "Angers",
    "Le Havre AC": "Le Havre",
    "Paris FC": "Paris FC",
    # Serie A (it.1)
    "Internazionale": "Inter",
    "Inter Milan": "Inter",
    "FC Internazionale": "Inter",
    "FC Internazionale Milano": "Inter",
    "AC Milan": "Milan",
    "AS Roma": "Roma",
    "SSC Napoli": "Napoli",
    "SS Lazio": "Lazio",
    "Juventus FC": "Juventus",
    "Atalanta BC": "Atalanta",
    "ACF Fiorentina": "Fiorentina",
    "Hellas Verona": "Verona",
    "Hellas Verona FC": "Verona",
    "Parma Calcio 1913": "Parma",
    "US Salernitana 1919": "Salernitana",
    "US Sassuolo": "Sassuolo",
    "US Sassuolo Calcio": "Sassuolo",
    "Udinese Calcio": "Udinese",
    "Torino FC": "Torino",
    "Genoa CFC": "Genoa",
    "Cagliari Calcio": "Cagliari",
    "Empoli FC": "Empoli",
    "US Lecce": "Lecce",
    "AC Monza": "Monza",
    "Frosinone Calcio": "Frosinone",
    "Spezia Calcio": "Spezia",
    "UC Sampdoria": "Sampdoria",
    "US Cremonese": "Cremonese",
    "Venezia FC": "Venezia",
    "Como 1907": "Como",
    "Pisa SC": "Pisa",
    "Bologna FC": "Bologna",
    "Bologna FC 1909": "Bologna",
    # La Liga (es.1)
    "Real Madrid CF": "Real Madrid",
    "Atletico Madrid": "Ath Madrid",
    "Atlético Madrid": "Ath Madrid",
    "Club Atletico de Madrid": "Ath Madrid",
    "Club Atlético de Madrid": "Ath Madrid",
    "Athletic Bilbao": "Ath Bilbao",
    "Athletic Club": "Ath Bilbao",
    "FC Barcelona": "Barcelona",
    "Real Betis": "Betis",
    "Real Betis Balompié": "Betis",
    "Real Sociedad": "Sociedad",
    "Real Sociedad de Fútbol": "Sociedad",
    "RC Celta": "Celta",
    "RC Celta de Vigo": "Celta",
    "Celta Vigo": "Celta",
    "RCD Espanyol": "Espanol",
    "RCD Espanyol de Barcelona": "Espanol",
    "Espanyol": "Espanol",
    "Rayo Vallecano": "Vallecano",
    "Rayo Vallecano de Madrid": "Vallecano",
    "Deportivo Alaves": "Alaves",
    "Deportivo Alavés": "Alaves",
    "Alavés": "Alaves",
    "Deportivo": "La Coruna",  # ESPN's name for Deportivo La Coruña (Alavés is "Alavés" there)
    "Deportivo La Coruna": "La Coruna",
    "Deportivo La Coruña": "La Coruna",
    "RC Deportivo": "La Coruna",
    "RC Deportivo La Coruña": "La Coruna",
    "Real Valladolid": "Valladolid",
    "Real Valladolid CF": "Valladolid",
    "Real Mallorca": "Mallorca",
    "RCD Mallorca": "Mallorca",
    "Real Oviedo": "Oviedo",
    "UD Las Palmas": "Las Palmas",
    "UD Almeria": "Almeria",
    "CD Leganes": "Leganes",
    "CD Leganés": "Leganes",
    "CA Osasuna": "Osasuna",
    "Villarreal CF": "Villarreal",
    "Valencia CF": "Valencia",
    "Sevilla FC": "Sevilla",
    "Getafe CF": "Getafe",
    "Girona FC": "Girona",
    "Granada CF": "Granada",
    "Cadiz CF": "Cadiz",
    "Cádiz CF": "Cadiz",
    "Elche CF": "Elche",
    "Levante UD": "Levante",
    # other leagues: ESPN names the learned aliases miss
    "LASK Linz": "LASK",
    "Olympiacos": "Olympiakos",
    "Olympiacos FC": "Olympiakos",
    "Olympiacos Piraeus": "Olympiakos",
    # openfootball European-cup spellings the cup resolver missed (their cup matches were dropped)
    "FC København": "FC Copenhagen",
    "Sporting Clube de Portugal": "Sp Lisbon",
    "Sporting Clube de Braga": "Sp Braga",
    "FC Basel 1893": "Basel",
    "Wisła Kraków": "Wisla",
    "Union SG": "St. Gilloise",
    "Union St.-Gilloise": "St. Gilloise",
    "Union Saint-Gilloise": "St. Gilloise",
    "Royale Union Saint-Gilloise": "St. Gilloise",
}

_LOWER_TEAM_MAP: dict[str, str] = {k.lower(): v for k, v in DEFAULT_TEAM_MAP.items()}
_ASCII_TEAM_MAP: dict[str, str] = {strip_accents(k).lower(): v for k, v in DEFAULT_TEAM_MAP.items()}


def canonical_club_name(name: str) -> str:
    """Normalize club spellings across ESPN, OpenFootball, and StatsBomb into football-data.co.uk names."""
    clean = " ".join(str(name or "").strip().split())
    if not clean:
        return ""
    return (
        DEFAULT_TEAM_MAP.get(clean)
        or _LOWER_TEAM_MAP.get(clean.lower())
        or _ASCII_TEAM_MAP.get(strip_accents(clean).lower())
        or clean
    )


# Club-name affixes dropped by the last-resort matcher ("FC Porto" -> "porto", "AC Milan" -> "milan")
AFFIXES = frozenset({"fc", "cf", "afc", "sc", "ac", "as", "ss", "ssc", "cd", "ud", "sd", "rc", "rcd", "club", "calcio", "1."})


def strip_affixes(key: str) -> str:
    toks = [t for t in key.replace("-", " ").split() if t not in AFFIXES]
    return " ".join(toks)


_TRANSLIT = str.maketrans({"ø": "o", "Ø": "o", "ł": "l", "Ł": "l", "æ": "ae", "Æ": "ae", "ß": "ss", "đ": "d", "ı": "i"})
_NAME_STOPWORDS = AFFIXES | frozenset(
    {"fk", "if", "bk", "sk", "ik", "ff", "bsc", "sv", "de", "e", "di", "la", "le", "du", "del", "do", "da"}
)


def club_name_tokens(name: str) -> frozenset[str]:
    """Distinctive words of a club name: transliterated, without affixes / numbers / genitive -s ('FC Basel 1893'
    -> {basel}, 'Djurgårdens IF' -> {djurgarden})."""
    key = re.sub(r"[^a-z0-9]+", " ", norm_key(str(name or "").translate(_TRANSLIT)))
    out = set()
    for tok in key.split():
        if tok in _NAME_STOPWORDS or tok.isdigit():
            continue
        out.add(tok[:-1] if len(tok) >= 6 and tok.endswith("s") else tok)
    return frozenset(out)


# Clubs rated from European cup results only (countries without league data): club-type words dropped from their
# names, English / local spellings of one word, and whole names that differ between openfootball and ESPN. Years stay:
# "CSKA 1948 Sofia" is not "CSKA Sofia".
_CUP_ONLY_AFFIXES = AFFIXES | frozenset(
    {"fk", "sk", "nk", "gnk", "hnk", "pfc", "mfk", "msk", "ns", "ks", "kf", "tc", "cs", "bk", "if", "ff", "ik", "sv"}
)
_CUP_ONLY_WORDS = {
    "prague": "praha",
    "nicosia": "nikosia",
    "kyiv": "kiev",
    "dynamo": "dinamo",
    "luhansk": "lugansk",
    "paphos": "pafos",
}
_CUP_ONLY_NAMES = {
    "red star belgrade": "crvena zvezda",
    "red star": "crvena zvezda",
    "steaua bucuresti": "fcsb",
    "ferencvarosi": "ferencvaros",
}


def cup_only_club_key(name: str) -> str:
    """The comparison key of a club rated from European cup results only: 'SK Slavia Praha', 'Slavia Prague' ->
    'slavia praha'; "Hapoel Be'er Sheva" -> 'hapoel beer sheva'; '1. FC Slovácko' -> 'slovacko'."""
    words = norm_key(str(name or "").translate(_TRANSLIT)).replace("-", " ").replace("/", " ").split()
    toks = [re.sub(r"[^a-z0-9]", "", w) for w in words if w not in _CUP_ONLY_AFFIXES]
    key = " ".join(_CUP_ONLY_WORDS.get(t, t) for t in toks if t and t not in _CUP_ONLY_AFFIXES)
    return _CUP_ONLY_NAMES.get(key, key)
