"use client";

import React, { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Calculator, PlusCircle, X } from "lucide-react";
import { convertOdds1X2, createCustomMatch } from "@/lib/apiClient";
import { t } from "@/lib/i18n";
import { formatPct } from "@/lib/probabilityFormatters";
import { useMatchStore } from "@/store/useMatchStore";
import type { OddsConvertResponse } from "@/types/match";

interface CustomMatchModalProps {
  open: boolean;
  onClose: () => void;
}

export function CustomMatchModal({ open, onClose }: CustomMatchModalProps) {
  const router = useRouter();
  const lang = useMatchStore((s) => s.lang);
  const setFullState = useMatchStore((s) => s.setFullState);
  const copy = t(lang);

  const [homeTeam, setHomeTeam] = useState("Manchester City");
  const [awayTeam, setAwayTeam] = useState("Real Madrid");
  const [league, setLeague] = useState("UEFA Champions League");
  const [mode, setMode] = useState<"xg" | "odds">("odds");

  const [lambdaH, setLambdaH] = useState("1.68");
  const [lambdaA, setLambdaA] = useState("1.32");

  const [oddsH, setOddsH] = useState("1.95");
  const [oddsD, setOddsD] = useState("3.65");
  const [oddsA, setOddsA] = useState("3.75");
  const [solvedOdds, setSolvedOdds] = useState<OddsConvertResponse | null>(null);

  const [initialMinute, setInitialMinute] = useState("55");
  const [homeGoals, setHomeGoals] = useState("1");
  const [awayGoals, setAwayGoals] = useState("0");
  const [addedTime, setAddedTime] = useState("4");
  const [koEnabled, setKoEnabled] = useState(false);
  const [koLeg1H, setKoLeg1H] = useState("1");
  const [koLeg1A, setKoLeg1A] = useState("1");
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (!open || mode !== "odds") return;
    const oh = Number(oddsH);
    const od = Number(oddsD);
    const oa = Number(oddsA);
    if (oh > 1.01 && od > 1.01 && oa > 1.01) {
      let active = true;
      void convertOdds1X2(oh, od, oa).then((res) => {
        if (active) setSolvedOdds(res);
      });
      return () => {
        active = false;
      };
    }
  }, [open, mode, oddsH, oddsD, oddsA]);

  if (!open) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!homeTeam.trim() || !awayTeam.trim() || submitting) return;
    setSubmitting(true);
    try {
      const created = await createCustomMatch({
        home_team: homeTeam.trim(),
        away_team: awayTeam.trim(),
        league_vi: league.trim() || "Trận Đấu Tự Tạo",
        league_en: league.trim() || "Custom Match Tracker",
        ...(mode === "odds"
          ? {
              odds_home: Math.max(1.02, Number(oddsH) || 2.0),
              odds_draw: Math.max(1.02, Number(oddsD) || 3.4),
              odds_away: Math.max(1.02, Number(oddsA) || 3.6),
            }
          : {
              lambda_home_pre: Math.max(0.1, Number(lambdaH) || 1.55),
              lambda_away_pre: Math.max(0.1, Number(lambdaA) || 1.2),
            }),
        initial_minute: Math.min(95, Math.max(0, Number(initialMinute) || 0)),
        home_goals: Math.max(0, Number(homeGoals) || 0),
        away_goals: Math.max(0, Number(awayGoals) || 0),
        home_reds: 0,
        away_reds: 0,
        added_time: Math.max(0, Number(addedTime) || 4),
        auto_tick: false,
        knockout: koEnabled
          ? {
              enabled: true,
              is_two_leg: true,
              first_leg_home_goals: Math.max(0, Number(koLeg1H) || 0),
              first_leg_away_goals: Math.max(0, Number(koLeg1A) || 0),
              home_penalty_skill: 0.515,
            }
          : undefined,
      });
      setFullState(created);
      onClose();
      router.push(`/match/custom?id=${encodeURIComponent(created.match.match_id)}`);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/75 backdrop-blur-sm">
      <div className="surface-card rounded-2xl max-w-lg w-full p-5 sm:p-6 space-y-4 max-h-[92vh] overflow-y-auto">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 className="text-lg font-bold text-white">
              {copy.customModalTitle}
            </h2>
            <p className="text-xs text-slate-400 mt-0.5">
              {copy.customModalDesc}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg surface-subtle text-slate-400 hover:text-white"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4 text-xs">
          {/* Team Names & Competition */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <label className="space-y-1">
              <span className="text-slate-300 font-medium">
                {copy.homeTeamLabel}
              </span>
              <input
                type="text"
                id="custom-home-team-input"
                required
                value={homeTeam}
                onChange={(e) => setHomeTeam(e.target.value)}
                className="w-full rounded-xl px-3 py-2 bg-slate-950 border border-slate-800 text-white"
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-300 font-medium">
                {copy.awayTeamLabel}
              </span>
              <input
                type="text"
                id="custom-away-team-input"
                required
                value={awayTeam}
                onChange={(e) => setAwayTeam(e.target.value)}
                className="w-full rounded-xl px-3 py-2 bg-slate-950 border border-slate-800 text-white"
              />
            </label>
          </div>

          <label className="block space-y-1">
            <span className="text-slate-300 font-medium">{copy.leagueLabel}</span>
            <input
              type="text"
              value={league}
              onChange={(e) => setLeague(e.target.value)}
              className="w-full rounded-xl px-3 py-2 bg-slate-950 border border-slate-800 text-white"
            />
          </label>

          {/* Pre-match Parameterization Mode: 1X2 Odds vs Direct xG */}
          <div className="grid grid-cols-2 gap-1 p-1 rounded-xl surface-subtle">
            <button
              type="button"
              id="custom-mode-odds-btn"
              onClick={() => setMode("odds")}
              className={`py-2 px-3 rounded-lg font-semibold transition ${
                mode === "odds"
                  ? "bg-emerald-500 text-slate-950"
                  : "text-slate-400 hover:text-white"
              }`}
            >
              {copy.inputModeOdds}
            </button>
            <button
              type="button"
              id="custom-mode-xg-btn"
              onClick={() => setMode("xg")}
              className={`py-2 px-3 rounded-lg font-semibold transition ${
                mode === "xg"
                  ? "bg-emerald-500 text-slate-950"
                  : "text-slate-400 hover:text-white"
              }`}
            >
              {copy.inputModeXG}
            </button>
          </div>

          {mode === "odds" ? (
            <div className="rounded-xl p-3 surface-subtle space-y-2.5">
              <div className="grid grid-cols-3 gap-2">
                <label className="space-y-1">
                  <span className="text-emerald-300 font-medium">1 (Home)</span>
                  <input
                    type="number"
                    id="custom-odds-home-input"
                    step="0.01"
                    min="1.02"
                    value={oddsH}
                    onChange={(e) => setOddsH(e.target.value)}
                    className="w-full rounded-lg px-2.5 py-1.5 bg-slate-950 border border-slate-800 font-mono text-white"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-slate-300 font-medium">X (Draw)</span>
                  <input
                    type="number"
                    id="custom-odds-draw-input"
                    step="0.01"
                    min="1.02"
                    value={oddsD}
                    onChange={(e) => setOddsD(e.target.value)}
                    className="w-full rounded-lg px-2.5 py-1.5 bg-slate-950 border border-slate-800 font-mono text-white"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-orange-300 font-medium">2 (Away)</span>
                  <input
                    type="number"
                    id="custom-odds-away-input"
                    step="0.01"
                    min="1.02"
                    value={oddsA}
                    onChange={(e) => setOddsA(e.target.value)}
                    className="w-full rounded-lg px-2.5 py-1.5 bg-slate-950 border border-slate-800 font-mono text-white"
                  />
                </label>
              </div>

              {solvedOdds && (
                <div className="flex flex-wrap items-center justify-between gap-2 pt-1.5 border-t border-slate-800/80 font-mono tabular-nums text-[11px] text-slate-300">
                  <span className="inline-flex items-center gap-1 text-emerald-300">
                    <Calculator className="w-3.5 h-3.5" />
                    λ₀ = ({solvedOdds.lambda_home_pre.toFixed(2)},{" "}
                    {solvedOdds.lambda_away_pre.toFixed(2)})
                  </span>
                  <span>
                    Fair: {formatPct(solvedOdds.fair_probabilities.home_win)} /{" "}
                    {formatPct(solvedOdds.fair_probabilities.draw)} /{" "}
                    {formatPct(solvedOdds.fair_probabilities.away_win)} (Margin{" "}
                    {solvedOdds.overround_pct}%)
                  </span>
                </div>
              )}
            </div>
          ) : (
            <div className="grid grid-cols-2 gap-3">
              <label className="space-y-1">
                <span className="text-emerald-300 font-medium">
                  λ_Home (xG₀)
                </span>
                <input
                  type="number"
                  step="0.05"
                  min="0.1"
                  max="5.0"
                  value={lambdaH}
                  onChange={(e) => setLambdaH(e.target.value)}
                  className="w-full rounded-lg px-3 py-2 bg-slate-950 border border-slate-800 font-mono text-white"
                />
              </label>
              <label className="space-y-1">
                <span className="text-orange-300 font-medium">
                  λ_Away (xG₀)
                </span>
                <input
                  type="number"
                  step="0.05"
                  min="0.1"
                  max="5.0"
                  value={lambdaA}
                  onChange={(e) => setLambdaA(e.target.value)}
                  className="w-full rounded-lg px-3 py-2 bg-slate-950 border border-slate-800 font-mono text-white"
                />
              </label>
            </div>
          )}

          {/* Initial Live Clock & Score */}
          <div className="grid grid-cols-4 gap-2">
            <label className="space-y-1">
              <span className="text-slate-400">{copy.currentMinuteLabel}</span>
              <input
                type="number"
                min="0"
                max="95"
                value={initialMinute}
                onChange={(e) => setInitialMinute(e.target.value)}
                className="w-full rounded-lg px-2.5 py-1.5 bg-slate-950 border border-slate-800 font-mono text-white"
              />
            </label>
            <label className="space-y-1">
              <span className="text-emerald-300">Bàn Chủ</span>
              <input
                type="number"
                min="0"
                max="10"
                value={homeGoals}
                onChange={(e) => setHomeGoals(e.target.value)}
                className="w-full rounded-lg px-2.5 py-1.5 bg-slate-950 border border-slate-800 font-mono text-white"
              />
            </label>
            <label className="space-y-1">
              <span className="text-orange-300">Bàn Khách</span>
              <input
                type="number"
                min="0"
                max="10"
                value={awayGoals}
                onChange={(e) => setAwayGoals(e.target.value)}
                className="w-full rounded-lg px-2.5 py-1.5 bg-slate-950 border border-slate-800 font-mono text-white"
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-400">Bù giờ</span>
              <input
                type="number"
                min="0"
                max="15"
                value={addedTime}
                onChange={(e) => setAddedTime(e.target.value)}
                className="w-full rounded-lg px-2.5 py-1.5 bg-slate-950 border border-slate-800 font-mono text-white"
              />
            </label>
          </div>

          {/* Optional 2-Leg Knockout Mode */}
          <div className="rounded-xl p-3 surface-subtle space-y-2">
            <label className="inline-flex items-center gap-2 text-slate-200 font-semibold cursor-pointer">
              <input
                type="checkbox"
                checked={koEnabled}
                onChange={(e) => setKoEnabled(e.target.checked)}
                className="accent-emerald-500 w-4 h-4"
              />
              <span>
                {lang === "vi"
                  ? "Thể thức Loại trực tiếp 2 lượt (Tính Hiệp phụ & Luân lưu)"
                  : "2-Leg Knockout Tie (Extra Time & Penalties)"}
              </span>
            </label>
            {koEnabled && (
              <div className="grid grid-cols-2 gap-2 pt-1">
                <label className="space-y-1">
                  <span className="text-emerald-300">
                    {lang === "vi" ? "Tỉ số Lượt đi — Chủ" : "1st Leg — Home"}
                  </span>
                  <input
                    type="number"
                    min="0"
                    max="10"
                    value={koLeg1H}
                    onChange={(e) => setKoLeg1H(e.target.value)}
                    className="w-full rounded-lg px-2.5 py-1.5 bg-slate-950 border border-slate-800 font-mono text-white"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-orange-300">
                    {lang === "vi" ? "Tỉ số Lượt đi — Khách" : "1st Leg — Away"}
                  </span>
                  <input
                    type="number"
                    min="0"
                    max="10"
                    value={koLeg1A}
                    onChange={(e) => setKoLeg1A(e.target.value)}
                    className="w-full rounded-lg px-2.5 py-1.5 bg-slate-950 border border-slate-800 font-mono text-white"
                  />
                </label>
              </div>
            )}
          </div>

          <div className="flex items-center justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 rounded-xl surface-subtle text-slate-300 hover:text-white font-medium"
            >
              {copy.cancel}
            </button>
            <button
              type="submit"
              id="submit-create-custom-match-btn"
              disabled={submitting}
              className="px-4 py-2 rounded-xl bg-emerald-500 text-slate-950 font-bold inline-flex items-center gap-1.5 hover:bg-emerald-400 transition"
            >
              <PlusCircle className="w-4 h-4" />
              <span>{copy.createAndOpen}</span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
