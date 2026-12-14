"""The one competition table: every id each data source uses for a competition, keyed by the ESPN-style slug the app
uses internally ("eng.1", "uefa.champions", "fifa.world").

A row says which feeds carry the competition (ESPN labels, football-data.org code, API-Football id, StatsBomb
competition id, openfootball/football.json league) and how the pre-match prior rates it: a football-data.co.uk
division for a domestic league, a cup code for a European cup, `cross_league` for club competitions without one
division, and the national-team rule (`is_national_team_competition`) for internationals.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

# How the import dialog groups the ESPN-synced competitions
SyncGroup = Literal["top5", "euro_club", "cups_global", "americas_asia", "intl"]


@dataclass(frozen=True)
class Competition:
    slug: str
    label_vi: str | None = None  # ESPN sync label; None = not synced from ESPN
    label_en: str | None = None
    division: str | None = None  # football-data.co.uk division (domestic league) or cup code (UCL / UEL / UECL)
    cross_league: bool = False  # a club competition pairing clubs from different leagues
    football_data_org: str | None = None
    api_football: int | None = None
    statsbomb: int | None = None
    openfootball: tuple[str, str] | None = None  # (league code, league name) in openfootball/football.json
    sync_group: SyncGroup | None = None  # the import dialog's group for an ESPN-synced competition

    @property
    def league_division(self) -> str | None:
        """The football-data.co.uk division of a domestic league (None for cups and internationals)."""
        return None if self.cross_league else self.division

    @property
    def labels(self) -> tuple[str, str] | None:
        return (self.label_vi, self.label_en) if self.label_vi and self.label_en else None

    @property
    def names(self) -> tuple[str, str] | None:
        """(vi, en) competition names without the feed suffix, for pickers."""
        if self.labels is None:
            return None
        return self.labels[0].removesuffix(" · ESPN"), self.labels[1].removesuffix(" · ESPN")


def _c(slug: str, vi: str | None = None, en: str | None = None, **kw: object) -> Competition:
    return Competition(slug, vi, en, **kw)  # type: ignore[arg-type]


# Order: the ESPN sync list order (Big-5 first), then the competitions only other sources carry.
COMPETITIONS: tuple[Competition, ...] = (
    _c("eng.1", "Ngoại Hạng Anh · ESPN", "Premier League · ESPN", sync_group="top5", division="E0", football_data_org="PL",
       api_football=39, statsbomb=2, openfootball=("en.1", "Premier League")),
    _c("esp.1", "La Liga · ESPN", "La Liga · ESPN", sync_group="top5", division="SP1", football_data_org="PD", api_football=140,
       statsbomb=11, openfootball=("es.1", "La Liga")),
    _c("ita.1", "Serie A · ESPN", "Serie A · ESPN", sync_group="top5", division="I1", football_data_org="SA", api_football=135,
       statsbomb=12, openfootball=("it.1", "Serie A")),
    _c("ger.1", "Bundesliga · ESPN", "Bundesliga · ESPN", sync_group="top5", division="D1", football_data_org="BL1", api_football=78,
       statsbomb=9, openfootball=("de.1", "1. Bundesliga")),
    _c("fra.1", "Ligue 1 · ESPN", "Ligue 1 · ESPN", sync_group="top5", division="F1", football_data_org="FL1", api_football=61,
       statsbomb=7, openfootball=("fr.1", "Ligue 1")),
    _c("ned.1", "Eredivisie · ESPN", "Eredivisie · ESPN", sync_group="euro_club", division="N1", football_data_org="DED", api_football=88),
    _c("por.1", "Primeira Liga · ESPN", "Primeira Liga · ESPN", sync_group="euro_club", division="P1", football_data_org="PPL",
       api_football=94),
    _c("eng.2", "EFL Championship · ESPN", "EFL Championship · ESPN", sync_group="euro_club", division="E1", football_data_org="ELC",
       api_football=40),
    _c("sco.1", "VĐQG Scotland · ESPN", "Scottish Premiership · ESPN", sync_group="euro_club", division="SC0", api_football=179),
    _c("bel.1", "VĐQG Bỉ · ESPN", "Belgian Pro League · ESPN", sync_group="euro_club", division="B1", api_football=144),
    _c("tur.1", "Süper Lig · ESPN", "Turkish Süper Lig · ESPN", sync_group="euro_club", division="T1", api_football=203),
    _c("uefa.champions", "UEFA Champions League · ESPN", "UEFA Champions League · ESPN", sync_group="cups_global", division="UCL",
       cross_league=True, football_data_org="CL", api_football=2, statsbomb=16),
    _c("uefa.europa", "UEFA Europa League · ESPN", "UEFA Europa League · ESPN", sync_group="cups_global", division="UEL", cross_league=True,
       api_football=3, statsbomb=35),
    _c("uefa.europa.conf", "UEFA Conference League · ESPN", "UEFA Conference League · ESPN", sync_group="cups_global", division="UECL",
       cross_league=True, api_football=848),
    _c("conmebol.libertadores", "Copa Libertadores · ESPN", "Copa Libertadores · ESPN", sync_group="cups_global", football_data_org="CLI"),
    _c("conmebol.sudamericana", "Copa Sudamericana · ESPN", "Copa Sudamericana · ESPN", sync_group="cups_global"),
    _c("afc.champions", "AFC Champions League · ESPN", "AFC Champions League · ESPN", sync_group="cups_global"),
    _c("concacaf.champions", "Concacaf Champions · ESPN", "Concacaf Champions Cup · ESPN", sync_group="cups_global"),
    _c("fifa.cwc", "FIFA Club World Cup · ESPN", "FIFA Club World Cup · ESPN", sync_group="cups_global", cross_league=True),
    _c("usa.1", "MLS · ESPN", "MLS · ESPN", sync_group="americas_asia", division="USA", api_football=253, statsbomb=44),
    _c("mex.1", "Liga MX · ESPN", "Liga MX · ESPN", sync_group="americas_asia", division="MEX", api_football=262),
    _c("bra.1", "Brasileirão Série A · ESPN", "Brasileirão Série A · ESPN", sync_group="americas_asia", division="BRA", football_data_org="BSA",
       api_football=71),
    _c("arg.1", "VĐQG Argentina · ESPN", "Argentine Liga Profesional · ESPN", sync_group="americas_asia", division="ARG", api_football=128),
    _c("jpn.1", "J.League · ESPN", "J1 League · ESPN", sync_group="americas_asia", division="JPN", api_football=98),
    _c("ksa.1", "Saudi Pro League · ESPN", "Saudi Pro League · ESPN", sync_group="americas_asia"),
    _c("aus.1", "A-League · ESPN", "A-League Men · ESPN", sync_group="americas_asia"),
    _c("uefa.euro", "UEFA Euro · ESPN", "UEFA Euro · ESPN", sync_group="intl", football_data_org="EC", api_football=4, statsbomb=55),
    _c("conmebol.america", "Copa América · ESPN", "Copa América · ESPN", sync_group="intl", api_football=9, statsbomb=223),
    _c("uefa.nations", "UEFA Nations League · ESPN", "UEFA Nations League · ESPN", sync_group="intl", api_football=5),
    _c("fifa.worldq.uefa", "Vòng Loại World Cup (UEFA)", "World Cup Qualifiers (UEFA)", sync_group="intl"),
    _c("fifa.worldq.conmebol", "Vòng Loại World Cup (Nam Mỹ)", "World Cup Qualifiers (CONMEBOL)", sync_group="intl"),
    _c("fifa.friendly", "Giao Hữu Quốc Tế · ESPN", "International Friendlies · ESPN", sync_group="intl", api_football=10),
    # not synced from ESPN
    _c("fifa.world", football_data_org="WC", api_football=1, statsbomb=43),
    _c("caf.nations", statsbomb=1267),
    _c("eng.3", division="E2"),
    _c("esp.2", division="SP2"),
    _c("ita.2", division="I2"),
    _c("ger.2", division="D2"),
    _c("fra.2", division="F2"),
    _c("gre.1", division="G1"),
    _c("aut.1", division="AUT"),
    _c("den.1", division="DNK"),
    _c("sui.1", division="SWZ"),
    _c("nor.1", division="NOR"),
    _c("swe.1", division="SWE"),
    _c("pol.1", division="POL"),
    _c("uefa.super_cup", cross_league=True),
    _c("club.friendly", cross_league=True),
)

BY_SLUG: dict[str, Competition] = {c.slug: c for c in COMPETITIONS}
_BY_FOOTBALL_DATA_ORG = {c.football_data_org: c for c in COMPETITIONS if c.football_data_org}
_BY_API_FOOTBALL = {c.api_football: c for c in COMPETITIONS if c.api_football is not None}
_BY_STATSBOMB = {c.statsbomb: c for c in COMPETITIONS if c.statsbomb is not None}

# Competitions synced from ESPN: Big-5 and other domestic leagues, continental cups, Americas / Asia, internationals
ESPN_SYNC_COMPETITIONS: tuple[Competition, ...] = tuple(c for c in COMPETITIONS if c.labels)
DEFAULT_SYNC_SLUGS: tuple[str, ...] = (
    "eng.1",
    "uefa.champions",
    "uefa.europa",
    "esp.1",
    "ita.1",
    "ger.1",
    "fra.1",
    "uefa.nations",
    "fifa.worldq.uefa",
    "fifa.friendly",
)

# ESPN men's senior national-team competitions (prefix match, so qualifiers such as "fifa.worldq.uefa" count).
# Women's & youth feeds are excluded explicitly: the results dataset only covers men's full internationals.
_NATIONAL_SLUG_PREFIXES: tuple[str, ...] = (
    "fifa.world",
    "fifa.friendly",
    "fifa.confederations",
    "uefa.euro",
    "uefa.nations",
    "conmebol.america",
    "caf.nations",
    "afc.asian",
    "concacaf.gold",
    "concacaf.nations",
)
_EXCLUDED_SLUG_TOKENS: tuple[str, ...] = ("wwc", "weuro", "women", "u17", "u19", "u20", "u21", "u23", "olympic")
_MAJOR_FINALS_SLUGS = frozenset(
    {"fifa.world", "uefa.euro", "conmebol.america", "caf.nations", "afc.asian", "concacaf.gold", "fifa.confederations"}
)


def _norm(slug: str | None) -> str:
    return (slug or "").strip().lower()


def by_slug(slug: str | None) -> Competition | None:
    return BY_SLUG.get(_norm(slug))


def slug_for_football_data_org(code: str | None) -> str | None:
    hit = _BY_FOOTBALL_DATA_ORG.get(str(code or ""))
    return hit.slug if hit else None


def football_data_org_code(slug: str | None) -> str | None:
    hit = by_slug(slug)
    return hit.football_data_org if hit else None


def slug_for_api_football(league_id: object) -> str | None:
    try:
        hit = _BY_API_FOOTBALL.get(int(league_id))  # type: ignore[call-overload]
    except (TypeError, ValueError):
        return None
    return hit.slug if hit else None


def by_statsbomb(competition_id: object) -> Competition | None:
    try:
        return _BY_STATSBOMB.get(int(competition_id))  # type: ignore[call-overload]
    except (TypeError, ValueError):
        return None


def is_national_team_competition(slug: str | None) -> bool:
    s = _norm(slug)
    if not s or any(tok in s for tok in _EXCLUDED_SLUG_TOKENS) or ".w." in f".{s}." or s.endswith(".w"):
        return False
    club = BY_SLUG.get(s)
    if club is not None and (club.cross_league or club.division is not None):
        return False  # a club competition, even when its slug shares a prefix ("uefa.europa" vs "uefa.euro")
    return s.startswith(_NATIONAL_SLUG_PREFIXES)


def is_major_finals_competition(slug: str | None) -> bool:
    return _norm(slug) in _MAJOR_FINALS_SLUGS


def club_division(slug: str | None) -> str | None:
    """The football-data.co.uk division (or European cup code) a club fixture of this competition is rated in."""
    hit = by_slug(slug)
    return hit.division if hit and not is_national_team_competition(hit.slug) else None


def is_club_rating_competition(slug: str | None) -> bool:
    """Club competitions the club Elo x GLM prior covers: a rated domestic league or a cross-league club competition."""
    hit = by_slug(slug)
    return hit is not None and not is_national_team_competition(hit.slug) and (
        hit.cross_league or hit.division is not None
    )
