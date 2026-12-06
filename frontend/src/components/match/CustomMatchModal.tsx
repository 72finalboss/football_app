"use client";

import React, { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { PlusCircle, Shield, X } from "lucide-react";
import { convertTeamStrength, createCustomMatch } from "@/lib/apiClient";
import { t } from "@/lib/i18n";
import { formatPct } from "@/lib/probabilityFormatters";
import { useMatchStore } from "@/store/useMatchStore";
import type { TeamStrengthConvertResponse } from "@/types/match";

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
  const [mode, setMode] = useState<"xg" | "ratings">("ratings");

  const [lambdaH, setLambdaH] = useState("1.68");
  const [lambdaA, setLambdaA] = useState("1.32");

  const [homeAtt, setHomeAtt] = useState(87);
  const [homeDef, setHomeDef] = useState(83);
  const [awayAtt, setAwayAtt] = useState(84);
  const [awayDef, setAwayDef] = useState(80);
  const [solvedStrength, setSolvedStrength] =
    useState<TeamStrengthConvertResponse | null>(null);

  const [initialMinute, setInitialMinute] = useState("55");
  const [homeGoals, setHomeGoals] = useState("1");
  const [awayGoals, setAwayGoals] = useState("0");
  const [addedTime, setAddedTime] = useState("4");
  const [koEnabled, setKoEnabled] = useState(false);
  const [koLeg1H, setKoLeg1H] = useState("1");
  const [koLeg1A, setKoLeg1A] = useState("1");
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (!open || mode !== "ratings") return;
    let active = true;
    void convertTeamStrength(homeAtt, homeDef, awayAtt, awayDef).then((res) => {
      if (active) setSolvedStrength(res);
    });
    return () => {
      active = false;
    };
  }, [open, mode, homeAtt, homeDef, awayAtt, awayDef]);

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
        ...(mode === "ratings"
          ? {
              home_attack: homeAtt,
              home_defense: homeDef,
              away_attack: awayAtt,
              away_defense: awayDef,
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
            <h2 className="text-lg font-bold text-white">{copy.customModalTitle}</h2>
            <p className="text-xs text-slate-400 mt-0.5">{copy.customModalDesc}</p>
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
              <span className="text-slate-300 font-medium">{copy.homeTeamLabel}</span>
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
              <span className="text-slate-300 font-medium">{copy.awayTeamLabel}</span>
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

          {/* Pre-match Parameterization Mode: Attack/Defense Ratings vs Direct xG */}
          <div className="grid grid-cols-2 gap-1 p-1 rounded-xl surface-subtle">
            <button
              type="button"
              id="custom-mode-ratings-btn"
              onClick={() => setMode("ratings")}
              className={`py-2 px-3 rounded-lg font-semibold transition ${
                mode === "ratings"
                  ? "bg-emerald-500 text-slate-950"
                  : "text-slate-400 hover:text-white"
              }`}
            >
              {copy.inputModeRatings}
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

          {mode === "ratings" ? (
            <div className="rounded-xl p-3.5 surface-subtle space-y-3">
              <div className="grid grid-cols-2 gap-3">
                <div className="space-y-2">
                  <div className="font-bold text-emerald-300 truncate">{homeTeam || "Home"}</div>
                  <label className="block space-y-1">
                    <div className="flex justify-between text-[11px] text-slate-400">
                      <span>{lang === "vi" ? "Tấn công" : "Attack"}</span>
                      <span className="font-mono text-white font-bold">{homeAtt}</span>
                    </div>
                    <input
                      type="range"
                      min={40}
                      max={99}
                      value={homeAtt}
                      onChange={(e) => setHomeAtt(Number(e.target.value))}
                      className="w-full pitch-slider"
                    />
                  </label>
                  <label className="block space-y-1">
                    <div className="flex justify-between text-[11px] text-slate-400">
                      <span>{lang === "vi" ? "Phòng ngự" : "Defense"}</span>
                      <span className="font-mono text-white font-bold">{homeDef}</span>
                    </div>
                    <input
                      type="range"
                      min={40}
                      max={99}
                      value={homeDef}
                      onChange={(e) => setHomeDef(Number(e.target.value))}
                      className="w-full pitch-slider"
                    />
                  </label>
                </div>

                <div className="space-y-2">
                  <div className="font-bold text-orange-300 truncate">{awayTeam || "Away"}</div>
                  <label className="block space-y-1">
                    <div className="flex justify-between text-[11px] text-slate-400">
                      <span>{lang === "vi" ? "Tấn công" : "Attack"}</span>
                      <span className="font-mono text-white font-bold">{awayAtt}</span>
                    </div>
                    <input
                      type="range"
                      min={40}
                      max={99}
                      value={awayAtt}
                      onChange={(e) => setAwayAtt(Number(e.target.value))}
                      className="w-full pitch-slider"
                    />
                  </label>
                  <label className="block space-y-1">
                    <div className="flex justify-between text-[11px] text-slate-400">
                      <span>{lang === "vi" ? "Phòng ngự" : "Defense"}</span>
                      <span className="font-mono text-white font-bold">{awayDef}</span>
                    </div>
                    <input
                      type="range"
                      min={40}
                      max={99}
                      value={awayDef}
                      onChange={(e) => setAwayDef(Number(e.target.value))}
                      className="w-full pitch-slider"
                    />
                  </label>
                </div>
              </div>

              {solvedStrength && (
                <div className="pt-2.5 border-t border-slate-800 space-y-1">
                  <div className="flex items-center justify-between text-[11px] font-mono">
                    <span className="text-slate-400 flex items-center gap-1 font-sans">
                      <Shield className="w-3.5 h-3.5 text-emerald-400" />
                      <span>{lang === "vi" ? "xG đầu trận ước tính:" : "Projected Pre-Match xG:"}</span>
                    </span>
                    <span className="text-emerald-300 font-bold">
                      λ₀ = ({solvedStrength.lambda_home_pre.toFixed(2)},{" "}
                      {solvedStrength.lambda_away_pre.toFixed(2)})
                    </span>
                  </div>
                  <div className="flex items-center justify-between text-[11px] font-mono text-slate-300">
                    <span>
                      {lang === "vi" ? "Dự báo đầu trận:" : "Kickoff Forecast:"}
                    </span>
                    <span>
                      {formatPct(solvedStrength.kickoff_probabilities.home_win)} /{" "}
                      {formatPct(solvedStrength.kickoff_probabilities.draw)} /{" "}
                      {formatPct(solvedStrength.kickoff_probabilities.away_win)}
                    </span>
                  </div>
                </div>
              )}
            </div>
          ) : (
            <div className="grid grid-cols-2 gap-3 rounded-xl p-3.5 surface-subtle">
              <label className="space-y-1">
                <span className="text-emerald-300 font-medium">
                  λ₀ {homeTeam || "Home"}
                </span>
                <input
                  type="number"
                  step="0.05"
                  min="0.1"
                  max="5"
                  value={lambdaH}
                  onChange={(e) => setLambdaH(e.target.value)}
                  className="w-full rounded-lg px-2.5 py-2 bg-slate-950 border border-slate-800 text-white font-mono"
                />
              </label>
              <label className="space-y-1">
                <span className="text-orange-300 font-medium">
                  λ₀ {awayTeam || "Away"}
                </span>
                <input
                  type="number"
                  step="0.05"
                  min="0.1"
                  max="5"
                  value={lambdaA}
                  onChange={(e) => setLambdaA(e.target.value)}
                  className="w-full rounded-lg px-2.5 py-2 bg-slate-950 border border-slate-800 text-white font-mono"
                />
              </label>
            </div>
          )}

          {/* Current Match Clock & Score */}
          <div className="grid grid-cols-4 gap-2">
            <label className="space-y-1">
              <span className="text-slate-400">{copy.currentMinuteLabel}</span>
              <input
                type="number"
                min={0}
                max={95}
                value={initialMinute}
                onChange={(e) => setInitialMinute(e.target.value)}
                className="w-full rounded-lg px-2 py-2 bg-slate-950 border border-slate-800 text-white font-mono text-center"
              />
            </label>
            <label className="space-y-1">
              <span className="text-emerald-300">{lang === "vi" ? "Bàn Chủ" : "Home G"}</span>
              <input
                type="number"
                min={0}
                max={12}
                value={homeGoals}
                onChange={(e) => setHomeGoals(e.target.value)}
                className="w-full rounded-lg px-2 py-2 bg-slate-950 border border-slate-800 text-white font-mono text-center"
              />
            </label>
            <label className="space-y-1">
              <span className="text-orange-300">{lang === "vi" ? "Bàn Khách" : "Away G"}</span>
              <input
                type="number"
                min={0}
                max={12}
                value={awayGoals}
                onChange={(e) => setAwayGoals(e.target.value)}
                className="w-full rounded-lg px-2 py-2 bg-slate-950 border border-slate-800 text-white font-mono text-center"
              />
            </label>
            <label className="space-y-1">
              <span className="text-slate-400">{lang === "vi" ? "Bù giờ" : "Added"}</span>
              <input
                type="number"
                min={0}
                max={15}
                value={addedTime}
                onChange={(e) => setAddedTime(e.target.value)}
                className="w-full rounded-lg px-2 py-2 bg-slate-950 border border-slate-800 text-white font-mono text-center"
              />
            </label>
          </div>

          {/* Optional 2-Leg Knockout */}
          <div className="rounded-xl p-3 surface-subtle space-y-2">
            <label className="inline-flex items-center gap-2 text-slate-200 font-semibold cursor-pointer">
              <input
                type="checkbox"
                checked={koEnabled}
                onChange={(e) => setKoEnabled(e.target.checked)}
                className="accent-emerald-500"
              />
              <span>
                {lang === "vi"
                  ? "Thể thức Loại trực tiếp 2 lượt (Hiệp phụ + Luân lưu)"
                  : "2-Leg Knockout Tie (Extra Time + Penalties)"}
              </span>
            </label>
            {koEnabled && (
              <div className="grid grid-cols-2 gap-3 pt-1">
                <label className="space-y-1">
                  <span className="text-emerald-300">
                    {lang === "vi" ? "Tỉ số Lượt đi (Chủ)" : "1st Leg Home Goals"}
                  </span>
                  <input
                    type="number"
                    min={0}
                    max={10}
                    value={koLeg1H}
                    onChange={(e) => setKoLeg1H(e.target.value)}
                    className="w-full rounded-lg px-2 py-1.5 bg-slate-950 border border-slate-800 text-white font-mono"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-orange-300">
                    {lang === "vi" ? "Tỉ số Lượt đi (Khách)" : "1st Leg Away Goals"}
                  </span>
                  <input
                    type="number"
                    min={0}
                    max={10}
                    value={koLeg1A}
                    onChange={(e) => setKoLeg1A(e.target.value)}
                    className="w-full rounded-lg px-2 py-1.5 bg-slate-950 border border-slate-800 text-white font-mono"
                  />
                </label>
              </div>
            )}
          </div>

          <div className="flex items-center justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2.5 rounded-xl surface-subtle text-slate-300 hover:text-white font-semibold"
            >
              {copy.cancel}
            </button>
            <button
              type="submit"
              id="submit-custom-match-btn"
              disabled={submitting}
              className="inline-flex items-center gap-1.5 px-4 py-2.5 rounded-xl bg-emerald-500 text-slate-950 font-bold hover:bg-emerald-400 transition disabled:opacity-50"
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
