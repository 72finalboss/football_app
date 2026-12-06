"use client";

import React, { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Crosshair, FileSpreadsheet, PlusCircle, Shield, X } from "lucide-react";
import {
  convertTeamSeasonStats,
  convertTeamStrength,
  createCustomMatch,
} from "@/lib/apiClient";
import { t } from "@/lib/i18n";
import { formatPct } from "@/lib/probabilityFormatters";
import { useMatchStore } from "@/store/useMatchStore";
import type { TeamStrengthConvertResponse } from "@/types/match";

interface CustomMatchModalProps {
  open: boolean;
  onClose: () => void;
}

const SAMPLE_ROSTER_CSV = `team,name,position,is_starter,xg_per90,xa_per90,defensive_impact_per90,penalty_conversion
home,Alisson Becker,GK,true,0.00,0.01,0.11,0.45
home,Virgil van Dijk,DF,true,0.08,0.03,0.22,0.74
home,Alexis Mac Allister,MF,true,0.16,0.21,0.12,0.85
home,Mohamed Salah,FW,true,0.58,0.34,-0.02,0.88
home,Luis Diaz,FW,true,0.36,0.22,-0.01,0.79
home,Darwin Nunez,FW,false,0.52,0.18,-0.03,0.81
home,Wataru Endo,MF,false,0.05,0.06,0.23,0.74
away,Thibaut Courtois,GK,true,0.00,0.01,0.13,0.44
away,Antonio Rudiger,DF,true,0.06,0.02,0.20,0.72
away,Jude Bellingham,MF,true,0.38,0.25,0.08,0.84
away,Kylian Mbappe,FW,true,0.66,0.26,-0.05,0.86
away,Luka Modric,MF,false,0.14,0.31,0.07,0.83
away,Brahim Diaz,FW,false,0.41,0.27,0.01,0.80`;

export function CustomMatchModal({ open, onClose }: CustomMatchModalProps) {
  const router = useRouter();
  const lang = useMatchStore((s) => s.lang);
  const setFullState = useMatchStore((s) => s.setFullState);
  const copy = t(lang);

  const [homeTeam, setHomeTeam] = useState("Liverpool");
  const [awayTeam, setAwayTeam] = useState("Real Madrid");
  const [league, setLeague] = useState("UEFA Champions League");
  const [mode, setMode] = useState<"season" | "ratings" | "xg">("season");

  // Season Stats (Empirical-Bayes Prior Calibration)
  const [homeMP, setHomeMP] = useState("28");
  const [homeGF, setHomeGF] = useState("64");
  const [homeGA, setHomeGA] = useState("24");
  const [homeXG90, setHomeXG90] = useState("");
  const [homeXGA90, setHomeXGA90] = useState("");

  const [awayMP, setAwayMP] = useState("28");
  const [awayGF, setAwayGF] = useState("61");
  const [awayGA, setAwayGA] = useState("27");
  const [awayXG90, setAwayXG90] = useState("");
  const [awayXGA90, setAwayXGA90] = useState("");

  // Team Ratings (1-100)
  const [homeAtt, setHomeAtt] = useState(87);
  const [homeDef, setHomeDef] = useState(83);
  const [awayAtt, setAwayAtt] = useState(85);
  const [awayDef, setAwayDef] = useState(81);

  // Direct xG
  const [lambdaH, setLambdaH] = useState("1.64");
  const [lambdaA, setLambdaA] = useState("1.32");

  const [solvedStrength, setSolvedStrength] =
    useState<TeamStrengthConvertResponse | null>(null);

  const [initialMinute, setInitialMinute] = useState("0");
  const [homeGoals, setHomeGoals] = useState("0");
  const [awayGoals, setAwayGoals] = useState("0");
  const [addedTime, setAddedTime] = useState("4");
  const [koEnabled, setKoEnabled] = useState(false);
  const [koLeg1H, setKoLeg1H] = useState("1");
  const [koLeg1A, setKoLeg1A] = useState("1");

  const [showCsvRoster, setShowCsvRoster] = useState(false);
  const [rosterCsv, setRosterCsv] = useState("");
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (!open) return;
    let active = true;
    if (mode === "season") {
      void convertTeamSeasonStats(
        {
          matches_played: Math.max(1, Number(homeMP) || 10),
          goals_for: homeGF !== "" ? Math.max(0, Number(homeGF)) : undefined,
          goals_against: homeGA !== "" ? Math.max(0, Number(homeGA)) : undefined,
          xg_for_per90: homeXG90 !== "" ? Math.max(0.1, Number(homeXG90)) : undefined,
          xga_per90: homeXGA90 !== "" ? Math.max(0.1, Number(homeXGA90)) : undefined,
        },
        {
          matches_played: Math.max(1, Number(awayMP) || 10),
          goals_for: awayGF !== "" ? Math.max(0, Number(awayGF)) : undefined,
          goals_against: awayGA !== "" ? Math.max(0, Number(awayGA)) : undefined,
          xg_for_per90: awayXG90 !== "" ? Math.max(0.1, Number(awayXG90)) : undefined,
          xga_per90: awayXGA90 !== "" ? Math.max(0.1, Number(awayXGA90)) : undefined,
        }
      ).then((res) => {
        if (active) setSolvedStrength(res);
      });
    } else if (mode === "ratings") {
      void convertTeamStrength(homeAtt, homeDef, awayAtt, awayDef).then((res) => {
        if (active) setSolvedStrength(res);
      });
    }
    return () => {
      active = false;
    };
  }, [
    open,
    mode,
    homeMP,
    homeGF,
    homeGA,
    homeXG90,
    homeXGA90,
    awayMP,
    awayGF,
    awayGA,
    awayXG90,
    awayXGA90,
    homeAtt,
    homeDef,
    awayAtt,
    awayDef,
  ]);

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
        ...(mode === "season"
          ? {
              home_season_stats: {
                matches_played: Math.max(1, Number(homeMP) || 10),
                goals_for: homeGF !== "" ? Math.max(0, Number(homeGF)) : undefined,
                goals_against: homeGA !== "" ? Math.max(0, Number(homeGA)) : undefined,
                xg_for_per90: homeXG90 !== "" ? Math.max(0.1, Number(homeXG90)) : undefined,
                xga_per90: homeXGA90 !== "" ? Math.max(0.1, Number(homeXGA90)) : undefined,
              },
              away_season_stats: {
                matches_played: Math.max(1, Number(awayMP) || 10),
                goals_for: awayGF !== "" ? Math.max(0, Number(awayGF)) : undefined,
                goals_against: awayGA !== "" ? Math.max(0, Number(awayGA)) : undefined,
                xg_for_per90: awayXG90 !== "" ? Math.max(0.1, Number(awayXG90)) : undefined,
                xga_per90: awayXGA90 !== "" ? Math.max(0.1, Number(awayXGA90)) : undefined,
              },
            }
          : mode === "ratings"
          ? {
              home_attack: homeAtt,
              home_defense: homeDef,
              away_attack: awayAtt,
              away_defense: awayDef,
            }
          : {
              lambda_home_pre: Math.max(0.1, Number(lambdaH) || 1.48),
              lambda_away_pre: Math.max(0.1, Number(lambdaA) || 1.22),
            }),
        initial_minute: Math.min(115, Math.max(0, Number(initialMinute) || 0)),
        home_goals: Math.max(0, Number(homeGoals) || 0),
        away_goals: Math.max(0, Number(awayGoals) || 0),
        home_reds: 0,
        away_reds: 0,
        added_time: Math.max(0, Number(addedTime) || 4),
        auto_tick: false,
        roster_csv: rosterCsv.trim() ? rosterCsv.trim() : undefined,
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
      <div className="surface-card rounded-2xl max-w-xl w-full p-5 sm:p-6 space-y-4 max-h-[92vh] overflow-y-auto">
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

          {/* 3-Mode Prior Selector */}
          <div className="grid grid-cols-3 gap-1 p-1 rounded-xl surface-subtle">
            <button
              type="button"
              id="custom-mode-season-btn"
              onClick={() => setMode("season")}
              className={`py-2 px-2 rounded-lg font-semibold transition ${
                mode === "season"
                  ? "bg-emerald-500 text-slate-950"
                  : "text-slate-400 hover:text-white"
              }`}
            >
              {copy.inputModeSeason}
            </button>
            <button
              type="button"
              id="custom-mode-ratings-btn"
              onClick={() => setMode("ratings")}
              className={`py-2 px-2 rounded-lg font-semibold transition ${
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
              className={`py-2 px-2 rounded-lg font-semibold transition ${
                mode === "xg"
                  ? "bg-emerald-500 text-slate-950"
                  : "text-slate-400 hover:text-white"
              }`}
            >
              {copy.inputModeXG}
            </button>
          </div>

          {mode === "season" ? (
            <div className="rounded-xl p-3.5 surface-subtle space-y-3">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                {/* Home Season Stats */}
                <div className="space-y-2">
                  <div className="font-bold text-emerald-300 truncate">{homeTeam || "Home"}</div>
                  <div className="grid grid-cols-3 gap-1.5">
                    <label className="space-y-0.5">
                      <span className="text-[10px] text-slate-400">MP</span>
                      <input
                        type="number"
                        id="season-home-mp"
                        min={1}
                        max={65}
                        value={homeMP}
                        onChange={(e) => setHomeMP(e.target.value)}
                        className="w-full rounded-lg px-2 py-1.5 bg-slate-950 border border-slate-800 text-white font-mono"
                      />
                    </label>
                    <label className="space-y-0.5">
                      <span className="text-[10px] text-slate-400">GF</span>
                      <input
                        type="number"
                        id="season-home-gf"
                        min={0}
                        max={200}
                        value={homeGF}
                        onChange={(e) => setHomeGF(e.target.value)}
                        className="w-full rounded-lg px-2 py-1.5 bg-slate-950 border border-slate-800 text-white font-mono"
                      />
                    </label>
                    <label className="space-y-0.5">
                      <span className="text-[10px] text-slate-400">GA</span>
                      <input
                        type="number"
                        id="season-home-ga"
                        min={0}
                        max={200}
                        value={homeGA}
                        onChange={(e) => setHomeGA(e.target.value)}
                        className="w-full rounded-lg px-2 py-1.5 bg-slate-950 border border-slate-800 text-white font-mono"
                      />
                    </label>
                  </div>
                  <div className="grid grid-cols-2 gap-1.5">
                    <input
                      type="number"
                      step="0.05"
                      placeholder="xG/90 (opt)"
                      value={homeXG90}
                      onChange={(e) => setHomeXG90(e.target.value)}
                      className="rounded-lg px-2 py-1.5 bg-slate-950 border border-slate-800 text-white font-mono text-[11px]"
                    />
                    <input
                      type="number"
                      step="0.05"
                      placeholder="xGA/90 (opt)"
                      value={homeXGA90}
                      onChange={(e) => setHomeXGA90(e.target.value)}
                      className="rounded-lg px-2 py-1.5 bg-slate-950 border border-slate-800 text-white font-mono text-[11px]"
                    />
                  </div>
                </div>

                {/* Away Season Stats */}
                <div className="space-y-2">
                  <div className="font-bold text-orange-300 truncate">{awayTeam || "Away"}</div>
                  <div className="grid grid-cols-3 gap-1.5">
                    <label className="space-y-0.5">
                      <span className="text-[10px] text-slate-400">MP</span>
                      <input
                        type="number"
                        id="season-away-mp"
                        min={1}
                        max={65}
                        value={awayMP}
                        onChange={(e) => setAwayMP(e.target.value)}
                        className="w-full rounded-lg px-2 py-1.5 bg-slate-950 border border-slate-800 text-white font-mono"
                      />
                    </label>
                    <label className="space-y-0.5">
                      <span className="text-[10px] text-slate-400">GF</span>
                      <input
                        type="number"
                        id="season-away-gf"
                        min={0}
                        max={200}
                        value={awayGF}
                        onChange={(e) => setAwayGF(e.target.value)}
                        className="w-full rounded-lg px-2 py-1.5 bg-slate-950 border border-slate-800 text-white font-mono"
                      />
                    </label>
                    <label className="space-y-0.5">
                      <span className="text-[10px] text-slate-400">GA</span>
                      <input
                        type="number"
                        id="season-away-ga"
                        min={0}
                        max={200}
                        value={awayGA}
                        onChange={(e) => setAwayGA(e.target.value)}
                        className="w-full rounded-lg px-2 py-1.5 bg-slate-950 border border-slate-800 text-white font-mono"
                      />
                    </label>
                  </div>
                  <div className="grid grid-cols-2 gap-1.5">
                    <input
                      type="number"
                      step="0.05"
                      placeholder="xG/90 (opt)"
                      value={awayXG90}
                      onChange={(e) => setAwayXG90(e.target.value)}
                      className="rounded-lg px-2 py-1.5 bg-slate-950 border border-slate-800 text-white font-mono text-[11px]"
                    />
                    <input
                      type="number"
                      step="0.05"
                      placeholder="xGA/90 (opt)"
                      value={awayXGA90}
                      onChange={(e) => setAwayXGA90(e.target.value)}
                      className="rounded-lg px-2 py-1.5 bg-slate-950 border border-slate-800 text-white font-mono text-[11px]"
                    />
                  </div>
                </div>
              </div>

              {solvedStrength && (
                <div className="pt-2.5 border-t border-slate-800 space-y-1 font-mono text-[11px]">
                  <div className="flex items-center justify-between">
                    <span className="text-slate-400 font-sans flex items-center gap-1">
                      <Shield className="w-3.5 h-3.5 text-emerald-400" />
                      <span>Empirical-Bayes Priors:</span>
                    </span>
                    <span className="text-emerald-300 font-bold">
                      λ₀ = ({solvedStrength.lambda_home_pre.toFixed(2)},{" "}
                      {solvedStrength.lambda_away_pre.toFixed(2)})
                    </span>
                  </div>
                  <div className="flex items-center justify-between text-slate-200">
                    <span>
                      1X2: {formatPct(solvedStrength.kickoff_probabilities.home_win)} /{" "}
                      {formatPct(solvedStrength.kickoff_probabilities.draw)} /{" "}
                      {formatPct(solvedStrength.kickoff_probabilities.away_win)}
                    </span>
                    {solvedStrength.most_likely_score && (
                      <span className="inline-flex items-center gap-1 text-amber-300 font-bold">
                        <Crosshair className="w-3 h-3" />
                        <span>
                          #1 Score {solvedStrength.most_likely_score.score} (
                          {formatPct(solvedStrength.most_likely_score.probability)})
                        </span>
                      </span>
                    )}
                  </div>
                </div>
              )}
            </div>
          ) : mode === "ratings" ? (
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
                <div className="pt-2 border-t border-slate-800 flex justify-between font-mono text-[11px] text-emerald-300">
                  <span>
                    λ₀ = ({solvedStrength.lambda_home_pre.toFixed(2)},{" "}
                    {solvedStrength.lambda_away_pre.toFixed(2)})
                  </span>
                  {solvedStrength.most_likely_score && (
                    <span>#1 Score: {solvedStrength.most_likely_score.score}</span>
                  )}
                </div>
              )}
            </div>
          ) : (
            <div className="grid grid-cols-2 gap-3 rounded-xl p-3.5 surface-subtle">
              <label className="space-y-1">
                <span className="text-emerald-300 font-medium">λ₀ {homeTeam || "Home"}</span>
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
                <span className="text-orange-300 font-medium">λ₀ {awayTeam || "Away"}</span>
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
                max={115}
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

          {/* Optional CSV Squad Roster Importer */}
          <div className="rounded-xl p-3 surface-subtle space-y-2">
            <div className="flex items-center justify-between">
              <button
                type="button"
                id="toggle-csv-roster-btn"
                onClick={() => setShowCsvRoster((p) => !p)}
                className="inline-flex items-center gap-1.5 font-semibold text-sky-300 hover:text-sky-200"
              >
                <FileSpreadsheet className="w-3.5 h-3.5" />
                <span>
                  {lang === "vi"
                    ? "Nhập Đội Hình Cầu Thủ CSV (Thay người & Luân lưu thực tế)"
                    : "Optional CSV Squad Roster (Real Sub Swaps & 5-Taker Shootout)"}
                </span>
              </button>
              {showCsvRoster && (
                <button
                  type="button"
                  onClick={() => setRosterCsv(SAMPLE_ROSTER_CSV)}
                  className="text-[11px] text-emerald-400 hover:underline font-semibold"
                >
                  {lang === "vi" ? "Điền mẫu CSV" : "Load Sample CSV"}
                </button>
              )}
            </div>
            {showCsvRoster && (
              <textarea
                rows={4}
                value={rosterCsv}
                onChange={(e) => setRosterCsv(e.target.value)}
                placeholder="team,name,position,is_starter,xg_per90,xa_per90,defensive_impact_per90,penalty_conversion"
                className="w-full rounded-lg p-2 bg-slate-950 border border-slate-800 text-slate-200 font-mono text-[11px]"
              />
            )}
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
                  ? "Thể thức Loại trực tiếp 2 lượt (Hiệp phụ + Luân lưu 5 lượt)"
                  : "2-Leg Knockout Tie (Extra Time + 5-Taker Penalties)"}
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

          <div className="flex items-center justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 rounded-xl surface-subtle text-slate-300 hover:text-white font-semibold"
            >
              {copy.cancel}
            </button>
            <button
              type="submit"
              id="submit-custom-match-btn"
              disabled={submitting}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-500 text-slate-950 font-bold hover:bg-emerald-400 transition"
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
