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
  createCustomMatch,
  fetchTeamPresets,
} from "@/lib/apiClient";
import { t } from "@/lib/i18n";
import { DEFAULT_ADDED_TIME } from "@/lib/offline/engine";
import { parseRosterCsv } from "@/lib/offline/roster";
import { formatPct } from "@/lib/probabilityFormatters";
import { useMatchStore } from "@/store/useMatchStore";
import type {
  TeamPresetEntry,
  TeamSeasonStatsInput,
  TeamStrengthConvertResponse,
} from "@/types/match";

interface CustomMatchModalProps {
  open: boolean;
  onClose: () => void;
}

// Names and positions only: per-90 numbers left out are filled with the calibrated position averages
// (add xg_per90,xa_per90,penalty_conversion columns only when you have real figures for a player).
const SAMPLE_ROSTER_CSV = `team,name,position,is_starter
home,Alisson Becker,GK,true
home,Virgil van Dijk,DF,true
home,Alexis Mac Allister,MF,true
home,Mohamed Salah,FW,true
home,Luis Diaz,FW,true
home,Darwin Nunez,FW,false
home,Wataru Endo,MF,false
away,Thibaut Courtois,GK,true
away,Antonio Rudiger,DF,true
away,Jude Bellingham,MF,true
away,Kylian Mbappe,FW,true
away,Luka Modric,MF,false
away,Brahim Diaz,FW,false`;

function toSeasonStats(mp: string, gf: string, ga: string): TeamSeasonStatsInput {
  return {
    matches_played: Math.max(0, Number(mp) || 0),
    goals_for: gf !== "" ? Math.max(0, Number(gf)) : undefined,
    goals_against: ga !== "" ? Math.max(0, Number(ga)) : undefined,
  };
}

export function CustomMatchModal({ open, onClose }: CustomMatchModalProps) {
  const router = useRouter();
  const lang = useMatchStore((s) => s.lang);
  const setFullState = useMatchStore((s) => s.setFullState);
  const copy = t(lang);

  const [homeTeam, setHomeTeam] = useState("Liverpool");
  const [awayTeam, setAwayTeam] = useState("Real Madrid");
  const [league, setLeague] = useState("UEFA Champions League");
  const [mode, setMode] = useState<"season" | "xg">("season");
  const [presetSeason, setPresetSeason] = useState<"2026-27" | "2025-26">("2026-27");
  // one value, as in the import window: a list that failed to load is not taken for a season without clubs
  const [clubPresets, setClubPresets] = useState<TeamPresetEntry[] | "loading" | "failed">("loading");
  const [presetRetries, setPresetRetries] = useState(0);
  const clubs = typeof clubPresets === "string" ? [] : clubPresets;

  const [homeMP, setHomeMP] = useState("28");
  const [homeGF, setHomeGF] = useState("64");
  const [homeGA, setHomeGA] = useState("24");

  const [awayMP, setAwayMP] = useState("28");
  const [awayGF, setAwayGF] = useState("61");
  const [awayGA, setAwayGA] = useState("27");

  const [lambdaH, setLambdaH] = useState("1.64");
  const [lambdaA, setLambdaA] = useState("1.32");

  const [solvedStrength, setSolvedStrength] =
    useState<TeamStrengthConvertResponse | null>(null);

  const [initialMinute, setInitialMinute] = useState("0");
  const [homeGoals, setHomeGoals] = useState("0");
  const [awayGoals, setAwayGoals] = useState("0");
  // empty = the calibrated mean second-half stoppage (the backend default)
  const [addedTime, setAddedTime] = useState("");
  const lastMinute = 90 + (addedTime.trim() !== "" && Number(addedTime) >= 0 ? Number(addedTime) : DEFAULT_ADDED_TIME);
  const [koEnabled, setKoEnabled] = useState(false);
  const [koLeg1H, setKoLeg1H] = useState("1");
  const [koLeg1A, setKoLeg1A] = useState("1");

  const [showCsvRoster, setShowCsvRoster] = useState(false);
  const [rosterCsv, setRosterCsv] = useState("");
  const [rosterCsvError, setRosterCsvError] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (!open || mode !== "season") return;
    let active = true;
    setClubPresets("loading");
    void fetchTeamPresets(presetSeason)
      .then((items) => {
        if (active) setClubPresets(items);
      })
      .catch((err: unknown) => {
        console.warn("Team presets failed to load.", err);
        if (active) setClubPresets("failed");
      });
    return () => {
      active = false;
    };
  }, [open, mode, presetSeason, presetRetries]);

  const applyClubPreset = (side: "home" | "away", teamId: string) => {
    const found = clubs.find((c) => c.team_id === teamId);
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
        toSeasonStats(homeMP, homeGF, homeGA),
        toSeasonStats(awayMP, awayGF, awayGA)
      )
        .then((res) => {
          if (active) setSolvedStrength(res);
        })
        .catch((err: unknown) => console.warn("Season-stats strength conversion failed.", err));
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
    awayMP,
    awayGF,
    awayGA,
  ]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!homeTeam.trim() || !awayTeam.trim() || submitting) return;
    const noPlayers = rosterCsv.trim() !== "" && parseRosterCsv(rosterCsv, homeTeam.trim(), awayTeam.trim()).length === 0;
    setRosterCsvError(noPlayers);
    if (noPlayers) {
      setShowCsvRoster(true);
      return;
    }
    setSubmitting(true);
    try {
      // made and kept on this device: nobody else sees it
      const created = createCustomMatch({
        home_team: homeTeam.trim(),
        away_team: awayTeam.trim(),
        league_vi: league.trim() || "Trận Đấu Tự Tạo",
        league_en: league.trim() || "Custom Match Tracker",
        ...(mode === "season"
          ? {
              home_season_stats: toSeasonStats(homeMP, homeGF, homeGA),
              away_season_stats: toSeasonStats(awayMP, awayGF, awayGA),
            }
          : {
              // a blank / invalid entry is left out: the engine then uses the calibrated average goals
              lambda_home_pre: Number(lambdaH) > 0 ? Number(lambdaH) : undefined,
              lambda_away_pre: Number(lambdaA) > 0 ? Number(lambdaA) : undefined,
            }),
        initial_minute: Math.min(lastMinute, Math.max(0, Number(initialMinute) || 0)),
        home_goals: Math.max(0, Number(homeGoals) || 0),
        away_goals: Math.max(0, Number(awayGoals) || 0),
        home_reds: 0,
        away_reds: 0,
        ...(addedTime.trim() !== "" && Number(addedTime) >= 0 ? { added_time: Number(addedTime) } : {}),
        auto_tick: false,
        roster_csv: rosterCsv.trim() ? rosterCsv.trim() : undefined,
        knockout: koEnabled
          ? {
              enabled: true,
              is_two_leg: true,
              first_leg_home_goals: Math.max(0, Number(koLeg1H) || 0),
              first_leg_away_goals: Math.max(0, Number(koLeg1A) || 0),
              home_penalty_skill: 0.5,
            }
          : undefined,
      });
      setFullState(created);
      onClose();
      router.push(`/match/custom?id=${encodeURIComponent(created.match.match_id)}`);
    } catch (err) {
      console.warn("Custom match creation failed.", err);
    } finally {
      setSubmitting(false);
    }
  };

  const modeTabs: { id: "season" | "xg"; domId: string; label: string }[] = [
    { id: "season", domId: "custom-mode-season-btn", label: copy.inputModeSeason },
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

          <div className="grid grid-cols-2 gap-1 p-1 rounded-xl bg-white/[0.03] border border-white/[0.07]">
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
                        ? `Điền nhanh CLB Top-5${clubs.length ? ` (${clubs.length} đội OpenFootball)` : ""}`
                        : `Quick-Fill Top-5 Club Stats${clubs.length ? ` (${clubs.length} OpenFootball Clubs)` : ""}`}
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
                  {clubs.length === 0 && (
                    <div className="flex items-center justify-between gap-3 text-[11px] text-[#646B78]">
                      <p role="status">
                        {clubPresets === "loading"
                          ? lang === "vi"
                            ? "Đang tải danh sách CLB..."
                            : "Loading clubs..."
                          : clubPresets === "failed"
                          ? lang === "vi"
                            ? "Không tải được danh sách CLB từ máy chủ. Bạn vẫn có thể tự nhập số liệu bên dưới."
                            : "The club list could not be loaded from the server. You can still type the numbers below."
                          : lang === "vi"
                          ? "Chưa có số liệu CLB cho mùa này. Bạn có thể tự nhập bên dưới."
                          : "No club numbers for this season yet. You can type them below."}
                      </p>
                      {clubPresets === "failed" && (
                        <button
                          type="button"
                          id="club-presets-retry-btn"
                          onClick={() => setPresetRetries(presetRetries + 1)}
                          className="px-3 py-1.5 rounded-full btn-editorial-ghost text-[11px] font-medium shrink-0"
                        >
                          {lang === "vi" ? "Thử lại" : "Try again"}
                        </button>
                      )}
                    </div>
                  )}
                  {clubs.length > 0 && (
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
                        {clubs.map((c) => (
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
                        {clubs.map((c) => (
                          <option key={c.team_id} value={c.team_id}>
                            {c.team_name} ({c.league_name}: {c.matches_played}MP · {c.goals_for}:{c.goals_against})
                          </option>
                        ))}
                      </select>
                    </div>
                  )}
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

          <div className="grid grid-cols-4 gap-2">
            {[
              { lbl: copy.currentMinuteLabel, val: initialMinute, set: setInitialMinute, max: lastMinute, tone: "text-[#9CA3AF]" },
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
            {rosterCsvError && (
              <p className="text-rose-300">
                {lang === "vi"
                  ? "Không đọc được cầu thủ nào: mỗi dòng cần ít nhất đội và tên, cách nhau bằng dấu phẩy."
                  : "No player could be read: each line needs at least a team and a name, separated by a comma."}
              </p>
            )}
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
