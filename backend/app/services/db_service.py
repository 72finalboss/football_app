"""Async SQLAlchemy 2.0 database layer: Custom Matches, What-If Logs, and Coach/Caster Smart Alerts."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text, UniqueConstraint, func, select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.pool import NullPool

from app.config import get_settings
from app.engine.fitted_params import default_prematch_lambdas
from app.schemas.analytics_schema import AlertRuleCreateRequest, AlertRuleResponse
from app.schemas.match_schema import MatchEvent

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    pass


class CustomMatchRecord(Base):
    """Persisted user-created Custom Match Tracker state and timeline events."""

    __tablename__ = "custom_matches"

    match_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    home_team: Mapped[str] = mapped_column(String(80), nullable=False)
    away_team: Mapped[str] = mapped_column(String(80), nullable=False)
    home_short: Mapped[str] = mapped_column(String(12), nullable=False)
    away_short: Mapped[str] = mapped_column(String(12), nullable=False)
    league_vi: Mapped[str] = mapped_column(String(80), default="Trận Đấu Tự Tạo")
    league_en: Mapped[str] = mapped_column(String(80), default="Custom Match Tracker")
    lambda_home_pre: Mapped[float] = mapped_column(Float, default=lambda: default_prematch_lambdas()[0])
    lambda_away_pre: Mapped[float] = mapped_column(Float, default=lambda: default_prematch_lambdas()[1])
    current_minute: Mapped[float] = mapped_column(Float, default=0.0)
    added_time: Mapped[int] = mapped_column(Integer, default=4)
    home_goals: Mapped[int] = mapped_column(Integer, default=0)
    away_goals: Mapped[int] = mapped_column(Integer, default=0)
    home_reds: Mapped[int] = mapped_column(Integer, default=0)
    away_reds: Mapped[int] = mapped_column(Integer, default=0)
    events_json: Mapped[str] = mapped_column(Text, default="[]")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
    )


class WhatIfLogRecord(Base):
    """Audit log of What-If queries and computed probability swings."""

    __tablename__ = "what_if_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    match_id: Mapped[str] = mapped_column(String(64), index=True)
    question: Mapped[str] = mapped_column(Text)
    lang: Mapped[str] = mapped_column(String(8), default="vi")
    intent_type: Mapped[str] = mapped_column(String(32))
    home_win_delta: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
    )


class AlertRuleRecord(Base):
    """Coach & Caster live match probability or tactical threat alert rule."""

    __tablename__ = "alert_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    match_id: Mapped[str] = mapped_column(String(64), index=True)
    metric: Mapped[str] = mapped_column(String(32))
    operator: Mapped[str] = mapped_column(String(8))
    threshold: Mapped[float] = mapped_column(Float)
    note: Mapped[str] = mapped_column(String(160), default="")
    triggered: Mapped[bool] = mapped_column(Boolean, default=False)
    triggered_minute: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
    )


class ProspectivePredictionRecord(Base):
    """Append-only pre-match prediction, written only while the fixture had not kicked off yet."""

    __tablename__ = "prospective_predictions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(64), index=True)
    league_slug: Mapped[str] = mapped_column(String(48))
    home_team: Mapped[str] = mapped_column(String(80))
    away_team: Mapped[str] = mapped_column(String(80))
    kickoff_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    predicted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    lambda_home: Mapped[float] = mapped_column(Float)
    lambda_away: Mapped[float] = mapped_column(Float)
    p_home: Mapped[float] = mapped_column(Float)
    p_draw: Mapped[float] = mapped_column(Float)
    p_away: Mapped[float] = mapped_column(Float)
    base_p_home: Mapped[float] = mapped_column(Float)
    base_p_draw: Mapped[float] = mapped_column(Float)
    base_p_away: Mapped[float] = mapped_column(Float)
    prior_source: Mapped[str] = mapped_column(String(24))
    model_version: Mapped[str] = mapped_column(String(16))


class ProspectiveResultRecord(Base):
    """Regulation-time (90') result of a fixture in the prospective ledger; written once, never updated."""

    __tablename__ = "prospective_results"

    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    kickoff_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status_name: Mapped[str] = mapped_column(String(32))
    home_goals_90: Mapped[int | None] = mapped_column(Integer, nullable=True)
    away_goals_90: Mapped[int | None] = mapped_column(Integer, nullable=True)
    outcome: Mapped[int] = mapped_column(Integer)  # 0 home win, 1 draw, 2 away win (after 90')


class ProspectiveInplayRecord(Base):
    """Append-only in-play prediction of a live fixture, at most one per 5-minute bucket of regulation time or its
    stoppage ("90+"), logged while the match was being played (its result did not exist yet); scored against the 90'
    result."""

    __tablename__ = "prospective_inplay"
    __table_args__ = (UniqueConstraint("event_id", "minute_bucket", name="uq_prospective_inplay_bucket"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(64), index=True)
    league_slug: Mapped[str] = mapped_column(String(48))
    home_team: Mapped[str] = mapped_column(String(80))
    away_team: Mapped[str] = mapped_column(String(80))
    kickoff_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    predicted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    minute: Mapped[float] = mapped_column(Float)
    # 0: 0-5', 1: 5-10', ... 17: 85-90', 18: 90+ (rows before 2026-12-16: 15-minute buckets 0-6; read `minute`)
    minute_bucket: Mapped[int] = mapped_column(Integer)
    home_goals: Mapped[int] = mapped_column(Integer)
    away_goals: Mapped[int] = mapped_column(Integer)
    home_reds: Mapped[int] = mapped_column(Integer)
    away_reds: Mapped[int] = mapped_column(Integer)
    lambda_home: Mapped[float] = mapped_column(Float)
    lambda_away: Mapped[float] = mapped_column(Float)
    p_home: Mapped[float] = mapped_column(Float)
    p_draw: Mapped[float] = mapped_column(Float)
    p_away: Mapped[float] = mapped_column(Float)
    base_p_home: Mapped[float] = mapped_column(Float)
    base_p_draw: Mapped[float] = mapped_column(Float)
    base_p_away: Mapped[float] = mapped_column(Float)
    live_stats_used: Mapped[bool] = mapped_column(Boolean)
    prior_source: Mapped[str] = mapped_column(String(24))
    model_version: Mapped[str] = mapped_column(String(16))


def _as_utc(dt: datetime) -> datetime:
    """SQLite drops tz info on read: every ledger timestamp is written in UTC."""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _normalize_async_db_url(raw_url: str) -> str:
    """The async driver's URL for a configured DATABASE_URL. A Postgres URL as hosts hand it out (Neon:
    `postgresql://...?sslmode=require&channel_binding=require`) also has its libpq options rewritten: SQLAlchemy passes
    the query string to asyncpg.connect as keyword arguments, and asyncpg takes neither. `sslmode` is asyncpg's `ssl`
    (same mode names); `channel_binding` has no asyncpg equivalent and is dropped (asyncpg signs in with plain
    SCRAM-SHA-256 over the TLS connection)."""
    if raw_url.startswith("sqlite:///") and "+aiosqlite" not in raw_url:
        return raw_url.replace("sqlite:///", "sqlite+aiosqlite:///", 1)
    if not raw_url.startswith(("postgres://", "postgresql://", "postgresql+asyncpg://")):
        return raw_url
    url = make_url("postgresql://" + raw_url.split("://", 1)[1]).set(drivername="postgresql+asyncpg")
    query = dict(url.query)
    sslmode = query.pop("sslmode", None)
    query.pop("channel_binding", None)
    if sslmode is not None and "ssl" not in query:
        query["ssl"] = sslmode
    return url.set(query=query).render_as_string(hide_password=False)


def _masked(raw_url: str) -> str:
    """The URL for a log line: the password hidden, nothing at all if it does not parse."""
    try:
        return make_url(_normalize_async_db_url(raw_url)).render_as_string(hide_password=True)
    except Exception:
        return "<DATABASE_URL that does not parse>"


def _alert_to_schema(rec: AlertRuleRecord, current_value: float | None = None) -> AlertRuleResponse:
    return AlertRuleResponse(
        id=rec.id,
        match_id=rec.match_id,
        metric=rec.metric,  # type: ignore[arg-type]
        operator=rec.operator,  # type: ignore[arg-type]
        threshold=rec.threshold,
        note=rec.note,
        triggered=rec.triggered,
        triggered_minute=rec.triggered_minute,
        current_value=current_value,
        created_at=rec.created_at.isoformat() if rec.created_at else "",
    )


class DatabaseService:
    """Manages async SQLAlchemy sessions and persistence for custom matches, alerts, and What-If logs."""

    def __init__(self) -> None:
        self._engine: AsyncEngine | None = None
        self._session_factory: async_sessionmaker[AsyncSession] | None = None
        self._connected: bool = False
        self._dialect: str = "sqlite"
        self._raw_url: str | None = None
        self._retry: asyncio.Task[None] | None = None

    async def init(self, db_url_override: str | None = None) -> None:
        raw_url = db_url_override or get_settings().database_url
        self._raw_url = raw_url
        self._dialect = "postgresql" if raw_url.startswith(("postgres:", "postgresql")) else "sqlite"
        try:
            url = _normalize_async_db_url(raw_url)  # inside the try: a malformed DATABASE_URL must not stop the app
            # Postgres (a hosted database, e.g. for the ledger): a new connection per session, none kept open. The
            # app writes rarely (the ledger: once per live match and 5-minute bucket, a sweep every 30 minutes), and a
            # kept connection goes stale whenever the host suspends an idle database (Neon: after 5 minutes).
            pool = {"poolclass": NullPool} if self._dialect == "postgresql" else {}
            self._engine = create_async_engine(url, echo=False, future=True, **pool)
            self._session_factory = async_sessionmaker(self._engine, expire_on_commit=False)
            async with self._engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            self._connected = True
        except Exception as exc:
            if self._engine is not None:
                await self._engine.dispose()
            self._engine = None
            self._session_factory = None
            self._connected = False
            # without this the app runs on with no custom matches, alerts or ledger and nothing says why
            logger.error("Database unavailable at %s (%s: %s)", _masked(raw_url), type(exc).__name__, exc)

    def start_retrying(self) -> None:
        """Try a database that could not be reached again every `database_retry_seconds` until it answers (a hosted
        one may be paused or restarting when the app starts). Nothing to do once connected."""
        if not self._connected and (self._retry is None or self._retry.done()):
            self._retry = asyncio.create_task(self._retry_until_connected())

    async def _retry_until_connected(self) -> None:
        while not self._connected:
            await asyncio.sleep(get_settings().database_retry_seconds)
            await self.init(self._raw_url)
        logger.info("Database connected at %s", _masked(self._raw_url or ""))

    async def close(self) -> None:
        if self._retry is not None:
            self._retry.cancel()
            try:
                await self._retry
            except asyncio.CancelledError:
                pass
            self._retry = None
        if self._engine is not None:
            await self._engine.dispose()
        self._engine = None
        self._session_factory = None
        self._connected = False

    async def upsert_custom_match(
        self,
        match_id: str,
        home_team: str,
        away_team: str,
        home_short: str,
        away_short: str,
        league_vi: str,
        league_en: str,
        lambda_home_pre: float,
        lambda_away_pre: float,
        current_minute: float,
        added_time: int,
        home_goals: int,
        away_goals: int,
        home_reds: int,
        away_reds: int,
        events: list[MatchEvent],
    ) -> None:
        if not self._connected or self._session_factory is None:
            return
        events_str = json.dumps([e.model_dump() for e in events], ensure_ascii=False)
        async with self._session_factory() as session:
            existing = await session.get(CustomMatchRecord, match_id)
            if existing is None:
                session.add(
                    CustomMatchRecord(
                        match_id=match_id,
                        home_team=home_team,
                        away_team=away_team,
                        home_short=home_short,
                        away_short=away_short,
                        league_vi=league_vi,
                        league_en=league_en,
                        lambda_home_pre=lambda_home_pre,
                        lambda_away_pre=lambda_away_pre,
                        current_minute=current_minute,
                        added_time=added_time,
                        home_goals=home_goals,
                        away_goals=away_goals,
                        home_reds=home_reds,
                        away_reds=away_reds,
                        events_json=events_str,
                    )
                )
            else:
                existing.current_minute = current_minute
                existing.added_time = added_time
                existing.home_goals = home_goals
                existing.away_goals = away_goals
                existing.home_reds = home_reds
                existing.away_reds = away_reds
                existing.events_json = events_str
            await session.commit()

    async def load_custom_matches(self) -> list[CustomMatchRecord]:
        if not self._connected or self._session_factory is None:
            return []
        async with self._session_factory() as session:
            result = await session.execute(select(CustomMatchRecord).order_by(CustomMatchRecord.created_at.desc()))
            return list(result.scalars().all())

    async def log_what_if_query(
        self,
        match_id: str,
        question: str,
        lang: str,
        intent_type: str,
        home_win_delta: float,
    ) -> None:
        if not self._connected or self._session_factory is None:
            return
        async with self._session_factory() as session:
            session.add(
                WhatIfLogRecord(
                    match_id=match_id,
                    question=question,
                    lang=lang,
                    intent_type=intent_type,
                    home_win_delta=home_win_delta,
                )
            )
            await session.commit()

    # --- Coach & Caster Smart Alert Rules ---

    async def create_alert_rule(self, req: AlertRuleCreateRequest) -> AlertRuleResponse | None:
        if not self._connected or self._session_factory is None:
            return None
        rec = AlertRuleRecord(
            match_id=req.match_id,
            metric=req.metric,
            operator=req.operator,
            threshold=req.threshold,
            note=req.note.strip(),
            triggered=False,
        )
        async with self._session_factory() as session:
            session.add(rec)
            await session.commit()
            await session.refresh(rec)
            return _alert_to_schema(rec)

    async def list_alert_rules(self, match_id: str | None = None) -> list[AlertRuleRecord]:
        if not self._connected or self._session_factory is None:
            return []
        async with self._session_factory() as session:
            stmt = select(AlertRuleRecord).order_by(AlertRuleRecord.created_at.desc())
            if match_id:
                stmt = stmt.where(AlertRuleRecord.match_id == match_id)
            res = await session.execute(stmt)
            return list(res.scalars().all())

    async def mark_alert_triggered(self, alert_id: int, minute: float) -> None:
        if not self._connected or self._session_factory is None:
            return
        async with self._session_factory() as session:
            rec = await session.get(AlertRuleRecord, alert_id)
            if rec and not rec.triggered:
                rec.triggered = True
                rec.triggered_minute = round(minute, 1)
                await session.commit()

    async def delete_alert_rule(self, alert_id: int) -> bool:
        if not self._connected or self._session_factory is None:
            return False
        async with self._session_factory() as session:
            rec = await session.get(AlertRuleRecord, alert_id)
            if rec is None:
                return False
            await session.delete(rec)
            await session.commit()
            return True

    async def add_prospective_prediction(self, row: dict[str, Any]) -> bool:
        """Append a pre-match prediction; refused at/after kick-off and skipped if identical to the latest one."""
        if not self._connected or self._session_factory is None:
            return False
        if _as_utc(row["predicted_at"]) >= _as_utc(row["kickoff_utc"]):
            return False
        async with self._session_factory() as session:
            latest = (
                await session.execute(
                    select(ProspectivePredictionRecord)
                    .where(ProspectivePredictionRecord.event_id == row["event_id"])
                    .order_by(ProspectivePredictionRecord.predicted_at.desc(), ProspectivePredictionRecord.id.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if (
                latest is not None
                and latest.lambda_home == row["lambda_home"]
                and latest.lambda_away == row["lambda_away"]
                and latest.prior_source == row["prior_source"]
                and latest.model_version == row["model_version"]
                and _as_utc(latest.kickoff_utc) == _as_utc(row["kickoff_utc"])
            ):
                return False
            session.add(ProspectivePredictionRecord(**row))
            await session.commit()
            return True

    async def record_prospective_result(self, row: dict[str, Any]) -> bool:
        """Store a fixture's final 90' result once; later sightings of the same fixture never overwrite it."""
        if not self._connected or self._session_factory is None:
            return False
        async with self._session_factory() as session:
            if await session.get(ProspectiveResultRecord, row["event_id"]) is not None:
                return False
            session.add(ProspectiveResultRecord(**row))
            await session.commit()
            return True

    async def load_prospective_pairs(self) -> list[dict[str, Any]]:
        """Each finished fixture with the LAST prediction timestamped strictly before its kick-off (if any)."""
        if not self._connected or self._session_factory is None:
            return []
        async with self._session_factory() as session:
            results = (await session.execute(select(ProspectiveResultRecord))).scalars().all()
            if not results:
                return []
            by_event: dict[str, list[ProspectivePredictionRecord]] = {}
            # every prediction, not an IN list of the finished fixtures: that takes one bind parameter per fixture,
            # and the drivers refuse more than about 32,000 (a few seasons of results)
            preds = (await session.execute(select(ProspectivePredictionRecord))).scalars().all()
            for pr in preds:
                by_event.setdefault(pr.event_id, []).append(pr)
        pairs: list[dict[str, Any]] = []
        for res in results:
            kickoff = _as_utc(res.kickoff_utc)
            valid = [pr for pr in by_event.get(res.event_id, []) if _as_utc(pr.predicted_at) < kickoff]
            if not valid:
                continue
            pr = max(valid, key=lambda x: (_as_utc(x.predicted_at), x.id))
            pairs.append(
                {
                    "event_id": res.event_id,
                    "league_slug": pr.league_slug,
                    "prior_source": pr.prior_source,
                    "model_version": pr.model_version,
                    "kickoff_utc": kickoff,
                    "predicted_at": _as_utc(pr.predicted_at),
                    "probs": (pr.p_home, pr.p_draw, pr.p_away),
                    "base_probs": (pr.base_p_home, pr.base_p_draw, pr.base_p_away),
                    "outcome": res.outcome,
                }
            )
        return pairs

    async def count_prospective_rows(self) -> tuple[int, int]:
        """(prediction rows, result rows) currently in the ledger."""
        if not self._connected or self._session_factory is None:
            return 0, 0
        async with self._session_factory() as session:
            n_pred = (await session.execute(select(func.count()).select_from(ProspectivePredictionRecord))).scalar_one()
            n_res = (await session.execute(select(func.count()).select_from(ProspectiveResultRecord))).scalar_one()
        return n_pred, n_res

    async def add_prospective_inplay(self, row: dict[str, Any]) -> bool:
        """Append an in-play prediction; refused once the fixture has a result, kept only for the first sighting of
        each (fixture, bucket)."""
        if not self._connected or self._session_factory is None:
            return False
        async with self._session_factory() as session:
            if await session.get(ProspectiveResultRecord, row["event_id"]) is not None:
                return False
            taken = (
                await session.execute(
                    select(ProspectiveInplayRecord.id).where(
                        ProspectiveInplayRecord.event_id == row["event_id"],
                        ProspectiveInplayRecord.minute_bucket == row["minute_bucket"],
                    )
                )
            ).first()
            if taken is not None:
                return False
            session.add(ProspectiveInplayRecord(**row))
            await session.commit()
            return True

    async def load_prospective_inplay_pairs(self) -> list[dict[str, Any]]:
        """Each in-play prediction of a finished fixture logged strictly before its result was recorded."""
        if not self._connected or self._session_factory is None:
            return []
        async with self._session_factory() as session:
            results = {r.event_id: r for r in (await session.execute(select(ProspectiveResultRecord))).scalars().all()}
            if not results:
                return []
            # every row, not an IN list of the finished fixtures (see load_prospective_pairs)
            rows = (await session.execute(select(ProspectiveInplayRecord))).scalars().all()
        pairs: list[dict[str, Any]] = []
        for r in rows:
            res = results.get(r.event_id)
            if res is None or _as_utc(r.predicted_at) >= _as_utc(res.recorded_at):
                continue
            pairs.append(
                {
                    "event_id": r.event_id,
                    "minute": r.minute,
                    "minute_bucket": r.minute_bucket,
                    "predicted_at": _as_utc(r.predicted_at),
                    "result_recorded_at": _as_utc(res.recorded_at),
                    "probs": (r.p_home, r.p_draw, r.p_away),
                    "base_probs": (r.base_p_home, r.base_p_draw, r.base_p_away),
                    "outcome": res.outcome,
                    "model_version": r.model_version,
                }
            )
        return pairs

    async def count_prospective_inplay_rows(self) -> int:
        if not self._connected or self._session_factory is None:
            return 0
        async with self._session_factory() as session:
            return (await session.execute(select(func.count()).select_from(ProspectiveInplayRecord))).scalar_one()

    async def prospective_inplay_minutes(self) -> list[tuple[str, float]]:
        """(event id, minute) of every in-play row: the ledger's coverage."""
        if not self._connected or self._session_factory is None:
            return []
        async with self._session_factory() as session:
            rows = await session.execute(select(ProspectiveInplayRecord.event_id, ProspectiveInplayRecord.minute))
            return [(str(e), float(m)) for e, m in rows.all()]

    def health_status(self) -> dict[str, Any]:
        return {
            "connected": self._connected,
            "dialect": self._dialect,
        }


db_service = DatabaseService()
