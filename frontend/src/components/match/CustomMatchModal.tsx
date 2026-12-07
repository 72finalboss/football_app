"use client";

import React, { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { AnimatePresence, motion } from "framer-motion";
import { ChevronDown, FileSpreadsheet, Plus, X } from "lucide-react";
import {
  EASE_EDITORIAL,
  MotionModal,
  SPRING_SNAPPY,
} from "@/components/motion/MotionPrimitives";
import {
  convertTeamSeasonStats,
  convertTeamStrength,
  createCustomMatch,
  fetchTeamPresets,
} from "@/lib/apiClient";
import { t } from "@/lib/i18n";
import { formatPct } from "@/lib/probabilityFormatters";
import { useMatchStore } from "@/store/useMatchStore";
import type { TeamPresetEntry, TeamStrengthConvertResponse } from "@/types/match";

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
  const [presetSeason, setPresetSeason] = useState<"2026-27" | "2025-26">("2026-27");
  const [clubPresets, setClubPresets] = useState<TeamPresetEntry[]>([]);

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

  const [homeAtt, setHomeAtt] = useState(87);
  const [homeDef, setHomeDef] = useState(83);
  const [awayAtt, setAwayAtt] = useState(85);
  const [awayDef, setAwayDef] = useState(81);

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
    if (!open || mode !== "season") return;
    let active = true;
    void fetchTeamPresets(presetSeason).then((items) => {
      if (active) setClubPresets(items);
    });
    return () => {
      active = false;
    };
  }, [open, mode, presetSeason]);

  const applyClubPreset = (side: "home" | "away", teamId: string) => {
    const found = clubPresets.find((c) => c.team_id === teamId);
    if (!found) return;
    if (side === "home") {
      setHomeTeam(found.team_name);
      setHomeMP(String(found.matches_played));
      setHomeGF(String(found.goals_for));
      setHomeGA(String(found.goals_against));
      setLeague(found.league_name);
    } else {
      setAwayTeam(found.team_name);
      setAwayMP(String(found.matches_played));
      setAwayGF(String(found.goals_for));
      setAwayGA(String(found.goals_against));
    }
  };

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

  const modeTabs: { id: "season" | "ratings" | "xg"; domId: string; label: string }[] = [
    { id: "season", domId: "custom-mode-season-btn", label: copy.inputModeSeason },
    { id: "ratings", domId: "custom-mode-ratings-btn", label: copy.inputModeRatings },
    { id: "xg", domId: "custom-mode-xg-btn", label: copy.inputModeXG },
  ];

  const inputCls =
    "w-full rounded-xl px-3 py-2 bg-[#090A0C] border border-white/[0.09] text-[#F5F6F8] placeholder:text-[#646B78] focus:outline-none focus:border-white/30 transition";

  return (
    <MotionModal open={open} onClose={onClose} id="custom-match-modal" maxWidthClass="max-w-xl">
      <div className="space-y-5">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold tracking-tight text-[#F5F6F8]">
              {copy.customModalTitle}
            </h2>
            <p className="text-xs text-[#9CA3AF] mt-1">{copy.customModalDesc}</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="p-2 rounded-full text-[#9CA3AF] hover:text-white hover:bg-white/[0.06] transition"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4 text-xs">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <label className="space-y-1.5">
              <span className="text-[#9CA3AF] font-medium">{copy.homeTeamLabel}</span>
              <input
                type="text"
                id="custom-home-team-input"
                required
                value={homeTeam}
                onChange={(e) => setHomeTeam(e.target.value)}
                className={inputCls}
              />
            </label>
            <label className="space-y-1.5">
              <span className="text-[#9CA3AF] font-medium">{copy.awayTeamLabel}</span>
              <input
                type="text"
                id="custom-away-team-input"
                required
                value={awayTeam}
                onChange={(e) => setAwayTeam(e.target.value)}
                className={inputCls}
              />
            </label>
          </div>

          <label className="block space-y-1.5">
            <span className="text-[#9CA3AF] font-medium">{copy.leagueLabel}</span>
            <input
              type="text"
              value={league}
              onChange={(e) => setLeague(e.target.value)}
              className={inputCls}
            />
          </label>

          {/* Sliding Prior Mode Switcher */}
          <div className="grid grid-cols-3 gap-1 p-1 rounded-xl bg-white/[0.03] border border-white/[0.07]">
            {modeTabs.map((item) => {
              const active = mode === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  id={item.domId}
                  onClick={() => setMode(item.id)}
                  className={`relative z-10 py-2 px-2 rounded-lg font-medium transition-colors ${
                    active ? "text-[#090A0C]" : "text-[#9CA3AF] hover:text-white"
                  }`}
                >
                  {active && (
                    <motion.span
                      layoutId="custom-modal-mode-pill"
                      transition={SPRING_SNAPPY}
                      className="absolute inset-0 -z-10 rounded-lg bg-[#F5F6F8]"
                    />
                  )}
                  <span className="truncate block">{item.label}</span>
                </button>
              );
            })}
          </div>

          <AnimatePresence mode="wait">
            {mode === "season" && (
              <motion.div
                key="season"
                initial={{ opacity: 0, y: 5 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -4 }}
                transition={{ duration: 0.18, ease: EASE_EDITORIAL }}
                className="py-3.5 hairline-t hairline-b space-y-4"
              >
                <div className="space-y-2 pb-3 hairline-b">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-[#646B78]">
                      {lang === "vi"
                        ? `Điền nhanh CLB Top-5 (${clubPresets.length} đội OpenFootball)`
                        : `Quick-Fill Top-5 Club Stats (${clubPresets.length} OpenFootball Clubs)`}
                    </span>
                    <div className="flex items-center gap-1 text-[10px] font-mono">
                      {(["2026-27", "2025-26"] as const).map((s) => (
                        <button
                          key={s}
                          type="button"
                          onClick={() => setPresetSeason(s)}
                          className={`px-2 py-0.5 rounded-full transition ${
                            presetSeason === s
                              ? "bg-[#F5F6F8] text-[#090A0C] font-semibold"
                              : "text-[#9CA3AF] hover:text-white border border-white/[0.1]"
                          }`}
                        >
                          {s}
                        </button>
                      ))}
                    </div>
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                    <select
                      id="home-club-preset-select"
                      defaultValue=""
                      onChange={(e) => {
                        applyClubPreset("home", e.target.value);
                      }}
                      className="rounded-lg px-2.5 py-1.5 bg-[#090A0C] border border-white/[0.1] text-[#D1D5DB] text-[11px] focus:outline-none focus:border-white/30"
                    >
                      <option value="">
                        {lang === "vi" ? "— Chọn CLB Chủ Nhà —" : "— Pick Home Club —"}
                      </option>
                      {clubPresets.map((c) => (
                        <option key={c.team_id} value={c.team_id}>
                          {c.team_name} ({c.league_name}: {c.matches_played}MP · {c.goals_for}:{c.goals_against})
                        </option>
                      ))}
                    </select>
                    <select
                      id="away-club-preset-select"
                      defaultValue=""
                      onChange={(e) => {
                        applyClubPreset("away", e.target.value);
                      }}
                      className="rounded-lg px-2.5 py-1.5 bg-[#090A0C] border border-white/[0.1] text-[#D1D5DB] text-[11px] focus:outline-none focus:border-white/30"
                    >
                      <option value="">
                        {lang === "vi" ? "— Chọn CLB Đội Khách —" : "— Pick Away Club —"}
                      </option>
                      {clubPresets.map((c) => (
                        <option key={c.team_id} value={c.team_id}>
                          {c.team_name} ({c.league_name}: {c.matches_played}MP · {c.goals_for}:{c.goals_against})
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                  <div className="space-y-2">
                    <div className="font-medium text-emerald-400 truncate">{homeTeam || "Home"}</div>
                    <div className="grid grid-cols-3 gap-1.5">
                      {[
                        { id: "season-home-mp", lbl: "MP", val: homeMP, set: setHomeMP, max: 65 },
                        { id: "season-home-gf", lbl: "GF", val: homeGF, set: setHomeGF, max: 200 },
                        { id: "season-home-ga", lbl: "GA", val: homeGA, set: setHomeGA, max: 200 },
                      ].map((f) => (
                        <label key={f.id} className="space-y-1">
                          <span className="text-[10px] font-mono text-[#646B78]">{f.lbl}</span>
                          <input
                            type="number"
                            id={f.id}
                            min={0}
                            max={f.max}
                            value={f.val}
                            onChange={(e) => f.set(e.target.value)}
                            className="w-full rounded-lg px-2 py-1.5 bg-[#090A0C] border border-white/[0.09] text-[#F5F6F8] font-mono"
                          />
                        </label>
                      ))}
                    </div>
                    <div className="grid grid-cols-2 gap-1.5">
                      <input
                        type="number"
                        step="0.05"
                        placeholder="xG/90 (opt)"
                        value={homeXG90}
                        onChange={(e) => setHomeXG90(e.target.value)}
                        className="rounded-lg px-2 py-1.5 bg-[#090A0C] border border-white/[0.09] text-[#F5F6F8] placeholder:text-[#646B78] font-mono text-[11px]"
                      />
                      <input
                        type="number"
                        step="0.05"
                        placeholder="xGA/90 (opt)"
                        value={homeXGA90}
                        onChange={(e) => setHomeXGA90(e.target.value)}
                        className="rounded-lg px-2 py-1.5 bg-[#090A0C] border border-white/[0.09] text-[#F5F6F8] placeholder:text-[#646B78] font-mono text-[11px]"
                      />
                    </div>
                  </div>

                  <div className="space-y-2">
                    <div className="font-medium text-amber-400 truncate">{awayTeam || "Away"}</div>
                    <div className="grid grid-cols-3 gap-1.5">
                      {[
                        { id: "season-away-mp", lbl: "MP", val: awayMP, set: setAwayMP, max: 65 },
                        { id: "season-away-gf", lbl: "GF", val: awayGF, set: setAwayGF, max: 200 },
                        { id: "season-away-ga", lbl: "GA", val: awayGA, set: setAwayGA, max: 200 },
                      ].map((f) => (
                        <label key={f.id} className="space-y-1">
                          <span className="text-[10px] font-mono text-[#646B78]">{f.lbl}</span>
                          <input
                            type="number"
                            id={f.id}
                            min={0}
                            max={f.max}
                            value={f.val}
                            onChange={(e) => f.set(e.target.value)}
                            className="w-full rounded-lg px-2 py-1.5 bg-[#090A0C] border border-white/[0.09] text-[#F5F6F8] font-mono"
                          />
                        </label>
                      ))}
                    </div>
                    <div className="grid grid-cols-2 gap-1.5">
                      <input
                        type="number"
                        step="0.05"
                        placeholder="xG/90 (opt)"
                        value={awayXG90}
                        onChange={(e) => setAwayXG90(e.target.value)}
                        className="rounded-lg px-2 py-1.5 bg-[#090A0C] border border-white/[0.09] text-[#F5F6F8] placeholder:text-[#646B78] font-mono text-[11px]"
                      />
                      <input
                        type="number"
                        step="0.05"
                        placeholder="xGA/90 (opt)"
                        value={awayXGA90}
                        onChange={(e) => setAwayXGA90(e.target.value)}
                        className="rounded-lg px-2 py-1.5 bg-[#090A0C] border border-white/[0.09] text-[#F5F6F8] placeholder:text-[#646B78] font-mono text-[11px]"
                      />
                    </div>
                  </div>
                </div>

                {solvedStrength && (
                  <div className="pt-3 hairline-t flex flex-wrap items-center justify-between gap-2 font-mono text-[11px] tabular-nums">
                    <span className="text-[#9CA3AF]">
                      λ₀{" "}
                      <strong className="text-[#F5F6F8]">
                        ({solvedStrength.lambda_home_pre.toFixed(2)},{" "}
                        {solvedStrength.lambda_away_pre.toFixed(2)})
                      </strong>
                      <span className="mx-2 text-[#4B5260]">·</span>
                      1X2 {formatPct(solvedStrength.kickoff_probabilities.home_win)} /{" "}
                      {formatPct(solvedStrength.kickoff_probabilities.draw)} /{" "}
                      {formatPct(solvedStrength.kickoff_probabilities.away_win)}
                    </span>
                    {solvedStrength.most_likely_score && (
                      <span className="text-emerald-400 font-semibold">
                        #1 FT {solvedStrength.most_likely_score.score.replace("-", "–")} (
                        {formatPct(solvedStrength.most_likely_score.probability)})
                      </span>
                    )}
                  </div>
                )}
              </motion.div>
            )}

            {mode === "ratings" && (
              <motion.div
                key="ratings"
                initial={{ opacity: 0, y: 5 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -4 }}
                transition={{ duration: 0.18, ease: EASE_EDITORIAL }}
                className="py-3.5 hairline-t hairline-b space-y-3"
              >
                <div className="grid grid-cols-2 gap-4">
                  <div className="space-y-2.5">
                    <div className="font-medium text-emerald-400 truncate">{homeTeam || "Home"}</div>
                    <label className="block space-y-1">
                      <div className="flex justify-between text-[11px] text-[#9CA3AF]">
                        <span>{lang === "vi" ? "Tấn công" : "Attack"}</span>
                        <span className="font-mono text-[#F5F6F8]">{homeAtt}</span>
                      </div>
                      <input type="range" min={40} max={99} value={homeAtt} onChange={(e) => setHomeAtt(Number(e.target.value))} className="w-full pitch-slider" />
                    </label>
                    <label className="block space-y-1">
                      <div className="flex justify-between text-[11px] text-[#9CA3AF]">
                        <span>{lang === "vi" ? "Phòng ngự" : "Defense"}</span>
                        <span className="font-mono text-[#F5F6F8]">{homeDef}</span>
                      </div>
                      <input type="range" min={40} max={99} value={homeDef} onChange={(e) => setHomeDef(Number(e.target.value))} className="w-full pitch-slider" />
                    </label>
                  </div>

                  <div className="space-y-2.5">
                    <div className="font-medium text-amber-400 truncate">{awayTeam || "Away"}</div>
                    <label className="block space-y-1">
                      <div className="flex justify-between text-[11px] text-[#9CA3AF]">
                        <span>{lang === "vi" ? "Tấn công" : "Attack"}</span>
                        <span className="font-mono text-[#F5F6F8]">{awayAtt}</span>
                      </div>
                      <input type="range" min={40} max={99} value={awayAtt} onChange={(e) => setAwayAtt(Number(e.target.value))} className="w-full pitch-slider" />
                    </label>
                    <label className="block space-y-1">
                      <div className="flex justify-between text-[11px] text-[#9CA3AF]">
                        <span>{lang === "vi" ? "Phòng ngự" : "Defense"}</span>
                        <span className="font-mono text-[#F5F6F8]">{awayDef}</span>
                      </div>
                      <input type="range" min={40} max={99} value={awayDef} onChange={(e) => setAwayDef(Number(e.target.value))} className="w-full pitch-slider" />
                    </label>
                  </div>
                </div>
                {solvedStrength && (
                  <div className="pt-2.5 hairline-t flex justify-between font-mono text-[11px] text-[#9CA3AF]">
                    <span>
                      λ₀ = ({solvedStrength.lambda_home_pre.toFixed(2)},{" "}
                      {solvedStrength.lambda_away_pre.toFixed(2)})
                    </span>
                    {solvedStrength.most_likely_score && (
                      <span className="text-emerald-400">
                        #1 Score {solvedStrength.most_likely_score.score.replace("-", "–")}
                      </span>
                    )}
                  </div>
                )}
              </motion.div>
            )}

            {mode === "xg" && (
              <motion.div
                key="xg"
                initial={{ opacity: 0, y: 5 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -4 }}
                transition={{ duration: 0.18, ease: EASE_EDITORIAL }}
                className="grid grid-cols-2 gap-3 py-3.5 hairline-t hairline-b"
              >
                <label className="space-y-1.5">
                  <span className="text-emerald-400 font-medium">λ₀ {homeTeam || "Home"}</span>
                  <input type="number" step="0.05" min="0.1" max="5" value={lambdaH} onChange={(e) => setLambdaH(e.target.value)} className={`${inputCls} font-mono`} />
                </label>
                <label className="space-y-1.5">
                  <span className="text-amber-400 font-medium">λ₀ {awayTeam || "Away"}</span>
                  <input type="number" step="0.05" min="0.1" max="5" value={lambdaA} onChange={(e) => setLambdaA(e.target.value)} className={`${inputCls} font-mono`} />
                </label>
              </motion.div>
            )}
          </AnimatePresence>

          {/* Current Match Clock & Score */}
          <div className="grid grid-cols-4 gap-2">
            {[
              { lbl: copy.currentMinuteLabel, val: initialMinute, set: setInitialMinute, max: 115, tone: "text-[#9CA3AF]" },
              { lbl: lang === "vi" ? "Bàn Chủ" : "Home G", val: homeGoals, set: setHomeGoals, max: 12, tone: "text-emerald-400" },
              { lbl: lang === "vi" ? "Bàn Khách" : "Away G", val: awayGoals, set: setAwayGoals, max: 12, tone: "text-amber-400" },
              { lbl: lang === "vi" ? "Bù giờ" : "Added", val: addedTime, set: setAddedTime, max: 15, tone: "text-[#9CA3AF]" },
            ].map((fld) => (
              <label key={fld.lbl} className="space-y-1">
                <span className={`text-[11px] ${fld.tone}`}>{fld.lbl}</span>
                <input
                  type="number"
                  min={0}
                  max={fld.max}
                  value={fld.val}
                  onChange={(e) => fld.set(e.target.value)}
                  className="w-full rounded-xl px-2 py-2 bg-[#090A0C] border border-white/[0.09] text-[#F5F6F8] font-mono text-center focus:outline-none focus:border-white/30"
                />
              </label>
            ))}
          </div>

          {/* Collapsible CSV Squad Roster */}
          <div className="pt-2 hairline-t space-y-2">
            <div className="flex items-center justify-between">
              <button
                type="button"
                id="toggle-csv-roster-btn"
                onClick={() => setShowCsvRoster((p) => !p)}
                className="inline-flex items-center gap-1.5 font-medium text-[#D1D5DB] hover:text-white transition"
              >
                <FileSpreadsheet className="w-3.5 h-3.5 text-[#9CA3AF]" />
                <span>
                  {lang === "vi"
                    ? "Đội hình cầu thủ CSV (tùy chọn)"
                    : "Optional CSV Squad Roster"}
                </span>
                <ChevronDown className={`w-3.5 h-3.5 text-[#646B78] transition-transform ${showCsvRoster ? "rotate-180" : ""}`} />
              </button>
              {showCsvRoster && (
                <button
                  type="button"
                  onClick={() => setRosterCsv(SAMPLE_ROSTER_CSV)}
                  className="text-[11px] text-emerald-400 hover:text-emerald-300 font-medium"
                >
                  {lang === "vi" ? "Điền mẫu CSV" : "Load Sample"}
                </button>
              )}
            </div>
            <AnimatePresence initial={false}>
              {showCsvRoster && (
                <motion.div
                  initial={{ opacity: 0, height: 0 }}
                  animate={{ opacity: 1, height: "auto" }}
                  exit={{ opacity: 0, height: 0 }}
                  transition={{ duration: 0.22, ease: EASE_EDITORIAL }}
                  className="overflow-hidden"
                >
                  <textarea
                    rows={4}
                    value={rosterCsv}
                    onChange={(e) => setRosterCsv(e.target.value)}
                    placeholder="team,name,position,is_starter,xg_per90,xa_per90,defensive_impact_per90,penalty_conversion"
                    className="w-full rounded-xl p-2.5 bg-[#090A0C] border border-white/[0.09] text-[#D1D5DB] font-mono text-[11px] focus:outline-none focus:border-white/30"
                  />
                </motion.div>
              )}
            </AnimatePresence>
          </div>

          {/* Optional 2-Leg Knockout */}
          <div className="pt-2 hairline-t space-y-2.5">
            <label className="inline-flex items-center gap-2 text-[#D1D5DB] font-medium cursor-pointer">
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
            <AnimatePresence initial={false}>
              {koEnabled && (
                <motion.div
                  initial={{ opacity: 0, height: 0 }}
                  animate={{ opacity: 1, height: "auto" }}
                  exit={{ opacity: 0, height: 0 }}
                  transition={{ duration: 0.2, ease: EASE_EDITORIAL }}
                  className="overflow-hidden"
                >
                  <div className="grid grid-cols-2 gap-3 pt-1">
                    <label className="space-y-1">
                      <span className="text-emerald-400">
                        {lang === "vi" ? "Lượt đi (Chủ)" : "1st Leg Home"}
                      </span>
                      <input type="number" min={0} max={10} value={koLeg1H} onChange={(e) => setKoLeg1H(e.target.value)} className={`${inputCls} font-mono`} />
                    </label>
                    <label className="space-y-1">
                      <span className="text-amber-400">
                        {lang === "vi" ? "Lượt đi (Khách)" : "1st Leg Away"}
                      </span>
                      <input type="number" min={0} max={10} value={koLeg1A} onChange={(e) => setKoLeg1A(e.target.value)} className={`${inputCls} font-mono`} />
                    </label>
                  </div>
                </motion.div>
              )}
            </AnimatePresence>
          </div>

          <div className="flex items-center justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 rounded-full btn-editorial-ghost font-medium"
            >
              {copy.cancel}
            </button>
            <button
              type="submit"
              id="submit-custom-match-btn"
              disabled={submitting}
              className="inline-flex items-center gap-1.5 px-5 py-2 rounded-full btn-editorial-primary disabled:opacity-40"
            >
              <Plus className="w-3.5 h-3.5" />
              <span>{copy.createAndOpen}</span>
            </button>
          </div>
        </form>
      </div>
    </MotionModal>
  );
}
