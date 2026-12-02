from contextlib import asynccontextmanager
import logging
import time

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
import uvicorn

from player_stats.api.routes import router
from player_stats.config import settings
from player_stats.rankings.sync_service import RankingsSyncManager
from player_stats.sources.orchestrator import SourceOrchestrator

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.orchestrator = SourceOrchestrator()
    app.state.sync_manager = RankingsSyncManager()
    yield


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=(
            "Production-grade FastAPI service for match-wise football player statistics across "
            "Top 5 European leagues, UEFA Champions League, and domestic cup competitions, "
            "backed by multi-source fallback, circuit breakers, rate limiting, and SQLite caching."
        ),
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def add_process_time_header(request: Request, call_next):
        start = time.perf_counter()
        response = await call_next(request)
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        response.headers["X-Process-Time-Ms"] = f"{elapsed_ms:.2f}"
        return response

    app.include_router(router)
    return app


app = create_app()


def run() -> None:
    uvicorn.run(
        "player_stats.main:app",
        host="0.0.0.0",
        port=8000,
        reload=False,
    )


if __name__ == "__main__":
    run()
