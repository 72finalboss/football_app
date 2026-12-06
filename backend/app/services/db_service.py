"""Async SQLAlchemy 2.0 database layer: Custom Matches, What-If Logs, and Coach/Caster Smart Alerts."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.config import get_settings
from app.schemas.analytics_schema import AlertRuleCreateRequest, AlertRuleResponse
from app.schemas.match_schema import MatchEvent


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
    lambda_home_pre: Mapped[float] = mapped_column(Float, default=1.55)
    lambda_away_pre: Mapped[float] = mapped_column(Float, default=1.20)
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


def _normalize_async_db_url(raw_url: str) -> str:
    if raw_url.startswith("postgresql://"):
        return raw_url.replace("postgresql://", "postgresql+asyncpg://", 1)
    if raw_url.startswith("postgres://"):
        return raw_url.replace("postgres://", "postgresql+asyncpg://", 1)
    if raw_url.startswith("sqlite:///") and "+aiosqlite" not in raw_url:
        return raw_url.replace("sqlite:///", "sqlite+aiosqlite:///", 1)
    return raw_url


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

    async def init(self, db_url_override: str | None = None) -> None:
        raw_url = db_url_override or get_settings().database_url
        url = _normalize_async_db_url(raw_url)
        self._dialect = "postgresql" if "postgresql" in url else "sqlite"
        try:
            self._engine = create_async_engine(url, echo=False, future=True)
            self._session_factory = async_sessionmaker(self._engine, expire_on_commit=False)
            async with self._engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            self._connected = True
        except Exception:
            self._connected = False

    async def close(self) -> None:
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

    def health_status(self) -> dict[str, Any]:
        return {
            "connected": self._connected,
            "dialect": self._dialect,
        }


db_service = DatabaseService()
