from enum import Enum
from pydantic import BaseModel


class CompetitionType(str, Enum):
    LEAGUE = "league"
    EUROPEAN = "european"
    CUP = "cup"


class CompetitionCode(str, Enum):
    # Top 5 Domestic Leagues
    EPL = "EPL"  # England - Premier League
    LA_LIGA = "LA_LIGA"  # Spain - La Liga
    BUNDESLIGA = "BUNDESLIGA"  # Germany - Bundesliga
    SERIE_A = "SERIE_A"  # Italy - Serie A
    LIGUE_1 = "LIGUE_1"  # France - Ligue 1

    # European Competitions
    UCL = "UCL"  # UEFA Champions League
    UEL = "UEL"  # UEFA Europa League (bonus)
    UECL = "UECL"  # UEFA Conference League (bonus)

    # Top 5 Domestic Cup Competitions
    FA_CUP = "FA_CUP"  # England - FA Cup
    EFL_CUP = "EFL_CUP"  # England - Carabao Cup / EFL Cup
    COPA_DEL_REY = "COPA_DEL_REY"  # Spain - Copa del Rey
    DFB_POKAL = "DFB_POKAL"  # Germany - DFB-Pokal
    COPPA_ITALIA = "COPPA_ITALIA"  # Italy - Coppa Italia
    COUPE_DE_FRANCE = "COUPE_DE_FRANCE"  # France - Coupe de France


class CompetitionInfo(BaseModel):
    code: CompetitionCode
    name: str
    country: str
    competition_type: CompetitionType
    fotmob_id: int | None = None
    sofascore_id: int | None = None
    fbref_id: str | None = None
    understat_slug: str | None = None
    api_football_id: int | None = None
    espn_slug: str | None = None


COMPETITIONS: dict[CompetitionCode, CompetitionInfo] = {
    # Top 5 Leagues
    CompetitionCode.EPL: CompetitionInfo(
        code=CompetitionCode.EPL,
        name="Premier League",
        country="England",
        competition_type=CompetitionType.LEAGUE,
        fotmob_id=47,
        sofascore_id=17,
        fbref_id="9",
        understat_slug="EPL",
        api_football_id=39,
        espn_slug="eng.1",
    ),
    CompetitionCode.LA_LIGA: CompetitionInfo(
        code=CompetitionCode.LA_LIGA,
        name="La Liga",
        country="Spain",
        competition_type=CompetitionType.LEAGUE,
        fotmob_id=87,
        sofascore_id=8,
        fbref_id="12",
        understat_slug="La_liga",
        api_football_id=140,
        espn_slug="esp.1",
    ),
    CompetitionCode.BUNDESLIGA: CompetitionInfo(
        code=CompetitionCode.BUNDESLIGA,
        name="Bundesliga",
        country="Germany",
        competition_type=CompetitionType.LEAGUE,
        fotmob_id=54,
        sofascore_id=35,
        fbref_id="20",
        understat_slug="Bundesliga",
        api_football_id=78,
        espn_slug="ger.1",
    ),
    CompetitionCode.SERIE_A: CompetitionInfo(
        code=CompetitionCode.SERIE_A,
        name="Serie A",
        country="Italy",
        competition_type=CompetitionType.LEAGUE,
        fotmob_id=55,
        sofascore_id=23,
        fbref_id="11",
        understat_slug="Serie_A",
        api_football_id=135,
        espn_slug="ita.1",
    ),
    CompetitionCode.LIGUE_1: CompetitionInfo(
        code=CompetitionCode.LIGUE_1,
        name="Ligue 1",
        country="France",
        competition_type=CompetitionType.LEAGUE,
        fotmob_id=53,
        sofascore_id=34,
        fbref_id="13",
        understat_slug="Ligue_1",
        api_football_id=61,
        espn_slug="fra.1",
    ),
    # European Competitions
    CompetitionCode.UCL: CompetitionInfo(
        code=CompetitionCode.UCL,
        name="UEFA Champions League",
        country="Europe",
        competition_type=CompetitionType.EUROPEAN,
        fotmob_id=42,
        sofascore_id=7,
        fbref_id="8",
        understat_slug=None,
        api_football_id=2,
        espn_slug="uefa.champions",
    ),
    CompetitionCode.UEL: CompetitionInfo(
        code=CompetitionCode.UEL,
        name="UEFA Europa League",
        country="Europe",
        competition_type=CompetitionType.EUROPEAN,
        fotmob_id=73,
        sofascore_id=679,
        fbref_id="19",
        understat_slug=None,
        api_football_id=3,
        espn_slug="uefa.europa",
    ),
    CompetitionCode.UECL: CompetitionInfo(
        code=CompetitionCode.UECL,
        name="UEFA Conference League",
        country="Europe",
        competition_type=CompetitionType.EUROPEAN,
        fotmob_id=10216,
        sofascore_id=17015,
        fbref_id="882",
        understat_slug=None,
        api_football_id=848,
        espn_slug="uefa.europa.conf",
    ),
    # Domestic Cups
    CompetitionCode.FA_CUP: CompetitionInfo(
        code=CompetitionCode.FA_CUP,
        name="FA Cup",
        country="England",
        competition_type=CompetitionType.CUP,
        fotmob_id=132,
        sofascore_id=19,
        fbref_id="514",
        understat_slug=None,
        api_football_id=45,
        espn_slug="eng.fa",
    ),
    CompetitionCode.EFL_CUP: CompetitionInfo(
        code=CompetitionCode.EFL_CUP,
        name="EFL Cup (Carabao Cup)",
        country="England",
        competition_type=CompetitionType.CUP,
        fotmob_id=133,
        sofascore_id=21,
        fbref_id="690",
        understat_slug=None,
        api_football_id=48,
        espn_slug="eng.league_cup",
    ),
    CompetitionCode.COPA_DEL_REY: CompetitionInfo(
        code=CompetitionCode.COPA_DEL_REY,
        name="Copa del Rey",
        country="Spain",
        competition_type=CompetitionType.CUP,
        fotmob_id=138,
        sofascore_id=329,
        fbref_id="569",
        understat_slug=None,
        api_football_id=143,
        espn_slug="esp.copa_del_rey",
    ),
    CompetitionCode.DFB_POKAL: CompetitionInfo(
        code=CompetitionCode.DFB_POKAL,
        name="DFB-Pokal",
        country="Germany",
        competition_type=CompetitionType.CUP,
        fotmob_id=209,
        sofascore_id=217,
        fbref_id="521",
        understat_slug=None,
        api_football_id=81,
        espn_slug="ger.dfb_pokal",
    ),
    CompetitionCode.COPPA_ITALIA: CompetitionInfo(
        code=CompetitionCode.COPPA_ITALIA,
        name="Coppa Italia",
        country="Italy",
        competition_type=CompetitionType.CUP,
        fotmob_id=141,
        sofascore_id=328,
        fbref_id="529",
        understat_slug=None,
        api_football_id=137,
        espn_slug="ita.coppa_italia",
    ),
    CompetitionCode.COUPE_DE_FRANCE: CompetitionInfo(
        code=CompetitionCode.COUPE_DE_FRANCE,
        name="Coupe de France",
        country="France",
        competition_type=CompetitionType.CUP,
        fotmob_id=134,
        sofascore_id=335,
        fbref_id="518",
        understat_slug=None,
        api_football_id=66,
        espn_slug="fra.coupe_de_france",
    ),
}


def resolve_competition(identifier: str) -> CompetitionInfo | None:
    """Resolve a competition by code or case-insensitive name/alias."""
    key = identifier.strip().upper().replace(" ", "_").replace("-", "_")
    if key in COMPETITIONS:
        return COMPETITIONS[CompetitionCode(key)]

    aliases = {
        "PREMIER_LEAGUE": CompetitionCode.EPL,
        "PL": CompetitionCode.EPL,
        "LALIGA": CompetitionCode.LA_LIGA,
        "LA_LIGA": CompetitionCode.LA_LIGA,
        "SERIEA": CompetitionCode.SERIE_A,
        "LIGUE1": CompetitionCode.LIGUE_1,
        "CHAMPIONS_LEAGUE": CompetitionCode.UCL,
        "UEFA_CHAMPIONS_LEAGUE": CompetitionCode.UCL,
        "EUROPA_LEAGUE": CompetitionCode.UEL,
        "CONFERENCE_LEAGUE": CompetitionCode.UECL,
        "CARABAO_CUP": CompetitionCode.EFL_CUP,
        "LEAGUE_CUP": CompetitionCode.EFL_CUP,
    }
    if key in aliases:
        return COMPETITIONS[aliases[key]]

    lower = identifier.strip().lower()
    for comp in COMPETITIONS.values():
        if comp.name.lower() == lower:
            return comp
    return None
