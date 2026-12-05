"""Async SQLAlchemy 2.0 database layer: Custom Matches, What-If Logs, Paper-Trade Portfolio, and Smart Alerts."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.config import get_settings
from app.schemas.analytics_schema import (
    AlertRuleCreateRequest,
    AlertRuleResponse,
    BankrollPoint,
    PaperTradeCreateRequest,
    PaperTradeResponse,
    PortfolioSummaryResponse,
)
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


class PaperTradeRecord(Base):
    """Virtual paper-trading slip entry for ROI & User-vs-Model Brier Score tracking."""

    __tablename__ = "paper_trades"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    match_id: Mapped[str] = mapped_column(String(64), index=True)
    match_label: Mapped[str] = mapped_column(String(120))
    market_key: Mapped[str] = mapped_column(String(64))
    selection_label: Mapped[str] = mapped_column(String(120))
    entry_minute: Mapped[float] = mapped_column(Float, default=0.0)
    model_prob: Mapped[float] = mapped_column(Float, default=0.5)
    user_prob: Mapped[float] = mapped_column(Float, default=0.5)
    taken_odds: Mapped[float] = mapped_column(Float, default=2.0)
    ev_at_entry_pct: Mapped[float] = mapped_column(Float, default=0.0)
    stake: Mapped[float] = mapped_column(Float, default=25.0)
    status: Mapped[str] = mapped_column(String(16), default="open")
    pnl: Mapped[float] = mapped_column(Float, default=0.0)
    outcome_binary: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
    )


class AlertRuleRecord(Base):
    """User-defined live match probability or market threshold alert rule."""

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


def _trade_to_schema(rec: PaperTradeRecord) -> PaperTradeResponse:
    return PaperTradeResponse(
        id=rec.id,
        match_id=rec.match_id,
        match_label=rec.match_label,
        market_key=rec.market_key,
        selection_label=rec.selection_label,
        entry_minute=rec.entry_minute,
        model_prob=rec.model_prob,
        user_prob=rec.user_prob,
        taken_odds=rec.taken_odds,
        ev_at_entry_pct=rec.ev_at_entry_pct,
        stake=rec.stake,
        status=rec.status,  # type: ignore[arg-type]
        pnl=round(rec.pnl, 2),
        outcome_binary=rec.outcome_binary,
        created_at=rec.created_at.isoformat() if rec.created_at else "",
    )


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
    """Manages async SQLAlchemy sessions and persistence for matches, trades, alerts, and logs."""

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

    # --- Paper-Trade Portfolio & Brier Score Calibration ---

    async def create_paper_trade(self, req: PaperTradeCreateRequest) -> PaperTradeResponse | None:
        if not self._connected or self._session_factory is None:
            return None
        ev_pct = round((req.model_prob * req.taken_odds - 1.0) * 100.0, 2)
        user_p = req.user_prob if req.user_prob is not None else min(0.99, max(0.01, req.model_prob))
        rec = PaperTradeRecord(
            match_id=req.match_id,
            match_label=req.match_label,
            market_key=req.market_key,
            selection_label=req.selection_label,
            entry_minute=req.entry_minute,
            model_prob=req.model_prob,
            user_prob=user_p,
            taken_odds=req.taken_odds,
            ev_at_entry_pct=ev_pct,
            stake=req.stake,
            status="open",
            pnl=0.0,
        )
        async with self._session_factory() as session:
            session.add(rec)
            await session.commit()
            await session.refresh(rec)
            return _trade_to_schema(rec)

    async def delete_paper_trade(self, trade_id: int) -> bool:
        if not self._connected or self._session_factory is None:
            return False
        async with self._session_factory() as session:
            rec = await session.get(PaperTradeRecord, trade_id)
            if rec is None:
                return False
            await session.delete(rec)
            await session.commit()
            return True

    async def settle_trade_manual(
        self,
        trade_id: int,
        outcome: str,
    ) -> PaperTradeResponse | None:
        """Settle a single paper trade as 'won', 'lost', or 'void'."""
        if not self._connected or self._session_factory is None:
            return None
        async with self._session_factory() as session:
            rec = await session.get(PaperTradeRecord, trade_id)
            if rec is None:
                return None
            if outcome == "won":
                rec.status = "won"
                rec.pnl = round(rec.stake * (rec.taken_odds - 1.0), 2)
                rec.outcome_binary = 1.0
            elif outcome == "lost":
                rec.status = "lost"
                rec.pnl = round(-rec.stake, 2)
                rec.outcome_binary = 0.0
            else:
                rec.status = "void"
                rec.pnl = 0.0
                rec.outcome_binary = None
            await session.commit()
            await session.refresh(rec)
            return _trade_to_schema(rec)

    async def settle_trades_for_match_score(
        self,
        match_id: str,
        final_home_goals: int,
        final_away_goals: int,
        home_qualified: bool | None = None,
    ) -> int:
        """Auto-settle open paper trades for a match given final full-time score."""
        if not self._connected or self._session_factory is None:
            return 0
        settled_count = 0
        async with self._session_factory() as session:
            res = await session.execute(
                select(PaperTradeRecord).where(
                    PaperTradeRecord.match_id == match_id,
                    PaperTradeRecord.status == "open",
                )
            )
            rows = list(res.scalars().all())
            tot = final_home_goals + final_away_goals
            for rec in rows:
                mk = rec.market_key
                won: bool | None = None
                if mk == "1x2_home":
                    won = final_home_goals > final_away_goals
                elif mk == "1x2_draw":
                    won = final_home_goals == final_away_goals
                elif mk == "1x2_away":
                    won = final_home_goals < final_away_goals
                elif mk == "dc_1x":
                    won = final_home_goals >= final_away_goals
                elif mk == "dc_x2":
                    won = final_away_goals >= final_home_goals
                elif mk == "dc_12":
                    won = final_home_goals != final_away_goals
                elif mk == "dnb_home":
                    won = None if final_home_goals == final_away_goals else (final_home_goals > final_away_goals)
                elif mk == "dnb_away":
                    won = None if final_home_goals == final_away_goals else (final_away_goals > final_home_goals)
                elif mk == "btts_yes":
                    won = final_home_goals >= 1 and final_away_goals >= 1
                elif mk == "btts_no":
                    won = not (final_home_goals >= 1 and final_away_goals >= 1)
                elif mk == "cs_home":
                    won = final_away_goals == 0
                elif mk == "cs_away":
                    won = final_home_goals == 0
                elif mk.startswith("over_"):
                    line = float(mk.removeprefix("over_").replace("_", "."))
                    won = tot > line
                elif mk.startswith("under_"):
                    line = float(mk.removeprefix("under_").replace("_", "."))
                    won = tot < line
                elif mk.startswith("home_over_"):
                    line = float(mk.removeprefix("home_over_").replace("_", "."))
                    won = final_home_goals > line
                elif mk.startswith("away_over_"):
                    line = float(mk.removeprefix("away_over_").replace("_", "."))
                    won = final_away_goals > line
                elif mk == "ko_home_qualify" and home_qualified is not None:
                    won = home_qualified
                elif mk == "ko_away_qualify" and home_qualified is not None:
                    won = not home_qualified
                else:
                    # Fallback settle for AH/other keys based on final match result
                    if mk.startswith("ah_home_"):
                        line = float(mk.removeprefix("ah_home_"))
                        diff = (final_home_goals - final_away_goals) + line
                        won = None if abs(diff) < 1e-6 else (diff > 0)
                    elif mk.startswith("ah_away_"):
                        line = float(mk.removeprefix("ah_away_"))
                        diff = (final_away_goals - final_home_goals) - line
                        won = None if abs(diff) < 1e-6 else (diff > 0)

                if won is True:
                    rec.status = "won"
                    rec.pnl = round(rec.stake * (rec.taken_odds - 1.0), 2)
                    rec.outcome_binary = 1.0
                elif won is False:
                    rec.status = "lost"
                    rec.pnl = round(-rec.stake, 2)
                    rec.outcome_binary = 0.0
                else:
                    rec.status = "void"
                    rec.pnl = 0.0
                    rec.outcome_binary = None
                settled_count += 1
            await session.commit()
        return settled_count

    async def get_portfolio_summary(self, starting_bankroll: float = 1000.0) -> PortfolioSummaryResponse:
        if not self._connected or self._session_factory is None:
            return PortfolioSummaryResponse(starting_bankroll=starting_bankroll, current_bankroll=starting_bankroll)
        async with self._session_factory() as session:
            res = await session.execute(select(PaperTradeRecord).order_by(PaperTradeRecord.created_at.asc()))
            all_rows = list(res.scalars().all())

        trades_desc = [_trade_to_schema(r) for r in reversed(all_rows)]
        running = starting_bankroll
        cum_pnl = 0.0
        staked_settled = 0.0
        won_cnt = 0
        lost_cnt = 0
        open_cnt = 0
        model_brier_terms: list[float] = []
        user_brier_terms: list[float] = []

        curve: list[BankrollPoint] = [
            BankrollPoint(index=0, label="Start", bankroll=round(starting_bankroll, 2), cumulative_pnl=0.0)
        ]

        for idx, rec in enumerate(all_rows, start=1):
            if rec.status == "open":
                open_cnt += 1
                continue
            cum_pnl += rec.pnl
            running += rec.pnl
            if rec.status in ("won", "lost"):
                staked_settled += rec.stake
            if rec.status == "won":
                won_cnt += 1
            elif rec.status == "lost":
                lost_cnt += 1
            if rec.outcome_binary is not None:
                model_brier_terms.append((rec.model_prob - rec.outcome_binary) ** 2)
                user_brier_terms.append((rec.user_prob - rec.outcome_binary) ** 2)
            curve.append(
                BankrollPoint(
                    index=idx,
                    label=f"#{rec.id} {rec.selection_label[:16]}",
                    bankroll=round(running, 2),
                    cumulative_pnl=round(cum_pnl, 2),
                )
            )

        decided = won_cnt + lost_cnt
        roi_pct = round((cum_pnl / staked_settled) * 100.0, 2) if staked_settled > 0 else 0.0
        win_rate = round((won_cnt / decided) * 100.0, 1) if decided > 0 else 0.0
        model_bs = round(sum(model_brier_terms) / len(model_brier_terms), 4) if model_brier_terms else None
        user_bs = round(sum(user_brier_terms) / len(user_brier_terms), 4) if user_brier_terms else None

        return PortfolioSummaryResponse(
            starting_bankroll=starting_bankroll,
            current_bankroll=round(running, 2),
            total_pnl=round(cum_pnl, 2),
            roi_pct=roi_pct,
            total_trades=len(all_rows),
            open_trades=open_cnt,
            won_trades=won_cnt,
            lost_trades=lost_cnt,
            win_rate_pct=win_rate,
            model_brier_score=model_bs,
            user_brier_score=user_bs,
            bankroll_curve=curve,
            trades=trades_desc,
        )

    # --- Smart Threshold Alert Rules ---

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
