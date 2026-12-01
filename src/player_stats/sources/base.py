import asyncio
import difflib
import re
import unicodedata
from abc import ABC, abstractmethod
from datetime import date
from typing import Any

import httpx
from pydantic import BaseModel

from player_stats.config import settings
from player_stats.models.competitions import CompetitionInfo
from player_stats.models.stats import MatchInfo, RawPlayerMatchStats
from player_stats.resilience.circuit_breaker import CircuitBreaker
from player_stats.resilience.rate_limiter import SlidingWindowRateLimiter


DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}


class MatchQuery(BaseModel):
    competition: CompetitionInfo
    season: str = "2024-2025"
    home_team: str
    away_team: str
    match_date: date | None = None
    match_id: str | None = None

    @property
    def season_start_year(self) -> str:
        match = re.search(r"(20\d{2})", self.season)
        return match.group(1) if match else "2024"

    @property
    def season_full(self) -> str:
        yr = int(self.season_start_year)
        return f"{yr}-{yr + 1}"

    @property
    def season_slash(self) -> str:
        yr = int(self.season_start_year)
        return f"{yr}/{yr + 1}"


class SourceResult(BaseModel):
    source_name: str
    match_info: MatchInfo
    players: list[RawPlayerMatchStats]


def strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


_TEAM_ALIASES: dict[str, str] = {
    "man city": "manchester city",
    "man utd": "manchester united",
    "man united": "manchester united",
    "spurs": "tottenham hotspur",
    "tottenham": "tottenham hotspur",
    "wolves": "wolverhampton wanderers",
    "newcastle": "newcastle united",
    "west ham": "west ham united",
    "brighton": "brighton and hove albion",
    "nottm forest": "nottingham forest",
    "psg": "paris saint germain",
    "paris sg": "paris saint germain",
    "paris saint-germain": "paris saint germain",
    "bayern": "bayern munich",
    "fc bayern munchen": "bayern munich",
    "bayern munchen": "bayern munich",
    "dortmund": "borussia dortmund",
    "bvb": "borussia dortmund",
    "leverkusen": "bayer leverkusen",
    "rb leipzig": "leipzig",
    "inter": "inter milan",
    "internazionale": "inter milan",
    "ac milan": "milan",
    "atletico": "atletico madrid",
    "atletico de madrid": "atletico madrid",
    "athletic club": "athletic bilbao",
    "barca": "barcelona",
    "fc barcelona": "barcelona",
    "real sociedad": "sociedad",
    "real betis": "betis",
}


def normalize_name(name: str) -> str:
    cleaned = strip_accents(name).lower().strip()
    cleaned = re.sub(r"[^a-z0-9\s]", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return _TEAM_ALIASES.get(cleaned, cleaned)


def names_match(a: str, b: str, threshold: float = 0.72) -> bool:
    na = normalize_name(a)
    nb = normalize_name(b)
    if not na or not nb:
        return False
    if na == nb or na in nb or nb in na:
        return True
    return difflib.SequenceMatcher(None, na, nb).ratio() >= threshold


class DataSourceError(Exception):
    """Raised when an upstream data source fails to provide valid match stats."""


class DataSourceAdapter(ABC):
    """Base class for all football data source adapters."""

    name: str
    priority: int = 100

    def __init__(self, rpm: int = 30) -> None:
        self.circuit_breaker = CircuitBreaker(
            name=self.name,
            failure_threshold=settings.cb_failure_threshold,
            recovery_timeout_seconds=settings.cb_recovery_timeout_seconds,
        )
        self.rate_limiter = SlidingWindowRateLimiter(max_requests=rpm, window_seconds=60.0)

    def supports_competition(self, comp: CompetitionInfo) -> bool:
        return True

    def is_configured(self) -> bool:
        return True

    @abstractmethod
    async def fetch_match_stats(self, query: MatchQuery) -> SourceResult:
        """Fetch raw player match stats for the requested match."""

    async def _request_with_retry(
        self,
        client: httpx.AsyncClient,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        params: dict[str, Any] | None = None,
    ) -> httpx.Response:
        merged_headers = {**DEFAULT_HEADERS, **(headers or {})}
        last_exc: Exception | None = None

        for attempt in range(settings.http_max_retries + 1):
            await self.rate_limiter.acquire()
            try:
                resp = await client.request(
                    method,
                    url,
                    headers=merged_headers,
                    params=params,
                    timeout=settings.http_timeout_seconds,
                )
                if resp.status_code in (429, 500, 502, 503, 504):
                    raise DataSourceError(f"{self.name} HTTP {resp.status_code} for {url}")
                if 400 <= resp.status_code < 500:
                    raise DataSourceError(
                        f"{self.name} HTTP {resp.status_code} (non-retryable) for {url}"
                    )
                resp.raise_for_status()
                return resp
            except httpx.HTTPStatusError as exc:
                if 400 <= exc.response.status_code < 500 and exc.response.status_code != 429:
                    raise DataSourceError(f"{self.name} HTTP {exc.response.status_code} for {url}") from exc
                last_exc = exc
            except (httpx.HTTPError, DataSourceError) as exc:
                if "non-retryable" in str(exc):
                    raise
                last_exc = exc
            if attempt < settings.http_max_retries:
                await asyncio.sleep(settings.http_retry_backoff_base * (2**attempt))

        raise DataSourceError(f"{self.name} request failed: {last_exc}") from last_exc
