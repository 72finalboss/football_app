"use client";

import React, { useState } from "react";
import Link from "next/link";
import {
  Check,
  Copy,
  FileText,
  Mic,
  Radio,
  Tv,
  Zap,
} from "lucide-react";
import { TacticalShotMapPanel } from "@/components/analytics/TacticalShotMapPanel";
import { formatPct } from "@/lib/probabilityFormatters";
import { useMatchStore } from "@/store/useMatchStore";
import type {
  BroadcastCasterDeskResponse,
  MatchAnalyticsResponse,
  MatchSummary,
} from "@/types/match";

interface BroadcastCasterDeskPanelProps {
  match: MatchSummary;
  desk: BroadcastCasterDeskResponse;
  analytics: MatchAnalyticsResponse;
  onStatsUpdated: () => Promise<void>;
}

const CATEGORY_COLORS: Record<string, string> = {
  breaking: "bg-rose-500/15 border-rose-500/35 text-rose-300",
  next_goal: "bg-amber-500/15 border-amber-500/35 text-amber-300",
  knockout: "bg-purple-500/15 border-purple-500/35 text-purple-300",
  finishing: "bg-sky-500/15 border-sky-500/35 text-sky-300",
  momentum: "bg-emerald-500/15 border-emerald-500/35 text-emerald-300",
  coach_call: "bg-teal-500/15 border-teal-500/35 text-teal-300",
  mvp: "bg-yellow-500/15 border-yellow-500/35 text-yellow-300",
};

export function BroadcastCasterDeskPanel({
  match,
  desk,
  analytics,
  onStatsUpdated,
}: BroadcastCasterDeskPanelProps) {
  const lang = useMatchStore((s) => s.lang);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [briefingOpen, setBriefingOpen] = useState(false);

  const handleCopy = async (id: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      // Fallback ignored in headless environments
    }
    setCopiedId(id);
    setTimeout(() => setCopiedId((prev) => (prev === id ? null : prev)), 1800);
  };

  const sw = desk.next_goal_swing;
  const hasKoSwing =
    sw.home_qualify_if_home_scores != null && sw.home_qualify_if_away_scores != null;
  const briefingText =
    lang === "vi" ? desk.briefing_markdown_vi : desk.briefing_markdown_en;

  return (
    <div id="broadcast-caster-desk-panel" className="space-y-4">
      {/* 1. Live Commentary Teleprompter & Next-Goal On-Air Cue */}
      <section className="surface-card rounded-2xl p-4 sm:p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2.5">
          <div>
            <h2 className="text-base sm:text-lg font-bold text-white flex items-center gap-2">
              <Mic className="w-4 h-4 text-sky-400" />
              <span>
                {lang === "vi"
                  ? "Bàn Bình Luận Viên Trực Tiếp (Live Caster Desk)"
                  : "Live Football Caster & Broadcast Desk"}
              </span>
            </h2>
            <p className="text-xs text-slate-400 mt-0.5">
              {lang === "vi"
                ? "Câu dẫn trực tiếp sẵn sàng đọc trên sóng, đòn bẩy bàn thắng kế tiếp & xuất đồ họa OBS Lower-Third."
                : "Ready-to-read on-air stat nuggets, instant next-goal swing cues & OBS lower-third overlay studio."}
            </p>
          </div>

          <div className="flex items-center gap-2 text-xs">
            <Link
              href={`/broadcast?match=${encodeURIComponent(match.match_id)}`}
              id="open-obs-studio-link"
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-sky-500/20 border border-sky-500/40 text-sky-200 hover:bg-sky-500/30 font-bold transition"
            >
              <Tv className="w-3.5 h-3.5" />
              <span>{lang === "vi" ? "Mở OBS Overlay Studio" : "Open OBS Overlay Studio"}</span>
            </Link>
            <button
              type="button"
              id="toggle-briefing-btn"
              onClick={() => setBriefingOpen((p) => !p)}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl surface-subtle text-slate-200 hover:text-white font-semibold transition"
            >
              <FileText className="w-3.5 h-3.5 text-emerald-400" />
              <span>{lang === "vi" ? "Báo Cáo H1/Live" : "Tactical Briefing"}</span>
            </button>
          </div>
        </div>

        {/* Instant Next-Goal Swing On-Air Preview */}
        <div className="rounded-xl p-3.5 bg-gradient-to-r from-emerald-500/10 via-slate-900/90 to-orange-500/10 border border-slate-700/80 space-y-2.5">
          <div className="flex items-center justify-between text-xs">
            <span className="font-bold text-amber-300 flex items-center gap-1.5">
              <Zap className="w-3.5 h-3.5" />
              <span>
                {lang === "vi"
                  ? "Đòn Bẩy Bàn Thắng Kế Tiếp (Dùng ngay trước Phạt góc / Đá phạt)"
                  : "Instant Next-Goal Leverage (Live Set-Piece & Attack Cue)"}
              </span>
            </span>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 text-xs">
            <div className="rounded-lg p-3 bg-slate-950/75 border border-emerald-500/30 space-y-1">
              <div className="text-[11px] text-emerald-300 font-semibold">
                {lang === "vi"
                  ? `Nếu ${match.home_team} ghi bàn tới →`
                  : `If ${match.home_team} score next →`}
              </div>
              <div className="flex items-baseline justify-between font-mono tabular-nums">
                <span className="text-lg font-extrabold text-white">
                  {formatPct(sw.if_home_scores.home_win)}
                </span>
                <span className="text-emerald-400 font-bold">
                  +{sw.home_goal_swing_pct.toFixed(1)}% {match.home_short}
                </span>
              </div>
              {hasKoSwing && (
                <div className="text-[11px] font-mono text-amber-300">
                  {lang === "vi" ? "Đi tiếp Knockout:" : "Knockout Qualify:"}{" "}
                  {formatPct(sw.home_qualify_if_home_scores!)}
                </div>
              )}
            </div>

            <div className="rounded-lg p-3 bg-slate-950/75 border border-orange-500/30 space-y-1">
              <div className="text-[11px] text-orange-300 font-semibold">
                {lang === "vi"
                  ? `Nếu ${match.away_team} ghi bàn tới →`
                  : `If ${match.away_team} score next →`}
              </div>
              <div className="flex items-baseline justify-between font-mono tabular-nums">
                <span className="text-lg font-extrabold text-white">
                  {formatPct(sw.if_away_scores.away_win)}
                </span>
                <span className="text-orange-400 font-bold">
                  +{sw.away_goal_swing_pct.toFixed(1)}% {match.away_short}
                </span>
              </div>
              {hasKoSwing && (
                <div className="text-[11px] font-mono text-amber-300">
                  {lang === "vi" ? `Đi tiếp ${match.home_short} tụt còn:` : `${match.home_short} Qualify drops to:`}{" "}
                  {formatPct(sw.home_qualify_if_away_scores!)}
                </div>
              )}
            </div>
          </div>

          <p className="text-xs text-slate-300 leading-relaxed">
            {lang === "vi" ? sw.summary_vi : sw.summary_en}
          </p>
        </div>

        {/* Collapsible Copyable Tactical Briefing */}
        {briefingOpen && (
          <div className="rounded-xl p-3.5 bg-slate-950/90 border border-slate-700 space-y-2">
            <div className="flex items-center justify-between text-xs">
              <span className="font-bold text-emerald-300">
                {lang === "vi"
                  ? "Bản Tóm Tắt Chiến Thuật & Bình Luận (Markdown)"
                  : "Halftime / Live Tactical & Broadcast Briefing (Markdown)"}
              </span>
              <button
                type="button"
                id="copy-briefing-btn"
                onClick={() => void handleCopy("briefing", briefingText)}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-emerald-500/20 text-emerald-300 font-semibold hover:bg-emerald-500/30 transition"
              >
                {copiedId === "briefing" ? (
                  <Check className="w-3.5 h-3.5" />
                ) : (
                  <Copy className="w-3.5 h-3.5" />
                )}
                <span>{copiedId === "briefing" ? "Copied!" : "Copy Briefing"}</span>
              </button>
            </div>
            <pre className="text-[11px] text-slate-300 whitespace-pre-wrap font-mono leading-relaxed max-h-60 overflow-y-auto">
              {briefingText}
            </pre>
          </div>
        )}

        {/* Prioritized On-Air Talking Points Feed */}
        <div className="space-y-2.5">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-300">
            <Radio className="w-3.5 h-3.5 text-rose-400 animate-pulse" />
            <span>
              {lang === "vi"
                ? `Thẻ Thông Tin Lên Sóng Tự Động (${desk.talking_points.length} điểm nhấn)`
                : `Auto-Generated On-Air Talking Points (${desk.talking_points.length} cues)`}
            </span>
          </div>

          <div className="space-y-2">
            {desk.talking_points.map((tp) => {
              const badgeCls =
                CATEGORY_COLORS[tp.category] ?? "bg-slate-800 border-slate-700 text-slate-300";
              const script = lang === "vi" ? tp.script_vi : tp.script_en;
              return (
                <div
                  key={tp.id}
                  className="rounded-xl p-3 surface-subtle border border-slate-800 space-y-1.5"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2 min-w-0">
                      <span
                        className={`px-2 py-0.5 rounded-md border font-mono text-[10px] font-bold shrink-0 ${badgeCls}`}
                      >
                        {lang === "vi" ? tp.badge_vi : tp.badge_en}
                      </span>
                      <span className="text-xs font-bold text-white truncate">
                        {lang === "vi" ? tp.headline_vi : tp.headline_en}
                      </span>
                    </div>
                    <div className="flex items-center gap-1.5 shrink-0">
                      {tp.metric_highlight && (
                        <span className="px-2 py-0.5 rounded bg-slate-900 font-mono text-[10px] text-slate-300">
                          {tp.metric_highlight}
                        </span>
                      )}
                      <button
                        type="button"
                        onClick={() => void handleCopy(tp.id, script)}
                        className="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-[11px] text-slate-200 font-semibold transition"
                      >
                        {copiedId === tp.id ? (
                          <Check className="w-3 h-3 text-emerald-400" />
                        ) : (
                          <Copy className="w-3 h-3" />
                        )}
                        <span>{copiedId === tp.id ? "Copied" : "Copy"}</span>
                      </button>
                    </div>
                  </div>
                  <p className="text-xs text-slate-300 leading-relaxed">{script}</p>
                </div>
              );
            })}
          </div>
        </div>
      </section>

      {/* 2. Pitch xG Shot-Map, Live Bayesian Telemetry & Broadcast MVP (Player WPA) */}
      <TacticalShotMapPanel
        match={match}
        analytics={analytics}
        onStatsUpdated={onStatsUpdated}
      />
    </div>
  );
}
