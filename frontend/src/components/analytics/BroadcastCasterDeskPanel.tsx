"use client";

import React, { useState } from "react";
import Link from "next/link";
import { AnimatePresence, motion } from "framer-motion";
import { ArrowUpRight, Check, Copy, FileText } from "lucide-react";
import { TacticalShotMapPanel } from "@/components/analytics/TacticalShotMapPanel";
import { AnimatedNumber, EASE_EDITORIAL } from "@/components/motion/MotionPrimitives";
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

// Restrained Editorial Obsidian tag tones — zero purple-on-dark
const CATEGORY_TONES: Record<string, string> = {
  breaking: "text-rose-400",
  next_goal: "text-amber-400",
  knockout: "text-amber-300",
  finishing: "text-[#D1D5DB]",
  momentum: "text-emerald-400",
  coach_call: "text-emerald-300",
  mvp: "text-[#F5F6F8]",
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
    <div id="broadcast-caster-desk-panel" className="space-y-7">
      {/* 1. Live Broadcast & Caster Desk */}
      <section className="surface-card rounded-2xl p-5 sm:p-6 space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-[#646B78]">
              On-Air Teleprompter · Next-Goal Leverage
            </p>
            <h2 className="text-base sm:text-lg font-semibold tracking-tight text-[#F5F6F8] mt-0.5">
              {lang === "vi" ? "Bàn bình luận viên trực tiếp" : "Live Football Caster Desk"}
            </h2>
          </div>

          <div className="flex items-center gap-2 text-xs">
            <Link
              href={`/broadcast?match=${encodeURIComponent(match.match_id)}`}
              id="open-obs-studio-link"
              className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full btn-editorial-primary"
            >
              <span>{lang === "vi" ? "OBS Overlay Studio" : "OBS Overlay Studio"}</span>
              <ArrowUpRight className="w-3.5 h-3.5" />
            </Link>
            <button
              type="button"
              id="toggle-briefing-btn"
              onClick={() => setBriefingOpen((p) => !p)}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full btn-editorial-ghost font-medium"
            >
              <FileText className="w-3.5 h-3.5" />
              <span>{lang === "vi" ? "Báo cáo H1/Live" : "Briefing"}</span>
            </button>
          </div>
        </div>

        {/* Instant Next-Goal Leverage — Flat Hairline Two-Column Split */}
        <div className="py-4 hairline-t hairline-b space-y-3">
          <div className="font-mono text-[10px] uppercase tracking-[0.14em] text-[#646B78]">
            {lang === "vi"
              ? "Đòn bẩy bàn thắng kế tiếp (Trước phạt góc / đá phạt)"
              : "Instant Next-Goal Leverage (Set-Piece Cue)"}
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-5 text-xs">
            <div className="space-y-1">
              <div className="text-[11px] text-[#9CA3AF]">
                {lang === "vi"
                  ? `Nếu ${match.home_team} ghi bàn tới`
                  : `If ${match.home_team} score next`}
              </div>
              <div className="flex items-baseline gap-3 font-mono tabular-nums">
                <span className="text-2xl font-light text-[#F5F6F8]">
                  <AnimatedNumber value={sw.if_home_scores.home_win * 100} decimals={1} suffix="%" />
                </span>
                <span className="text-xs font-medium text-emerald-400">
                  +{sw.home_goal_swing_pct.toFixed(1)}% {match.home_short}
                </span>
              </div>
              {hasKoSwing && (
                <div className="text-[11px] font-mono text-[#646B78]">
                  {lang === "vi" ? "Đi tiếp Knockout:" : "Knockout Qualify:"}{" "}
                  <span className="text-[#D1D5DB]">{formatPct(sw.home_qualify_if_home_scores!)}</span>
                </div>
              )}
            </div>

            <div className="sm:pl-5 sm:border-l sm:border-white/[0.075] space-y-1">
              <div className="text-[11px] text-[#9CA3AF]">
                {lang === "vi"
                  ? `Nếu ${match.away_team} ghi bàn tới`
                  : `If ${match.away_team} score next`}
              </div>
              <div className="flex items-baseline gap-3 font-mono tabular-nums">
                <span className="text-2xl font-light text-[#F5F6F8]">
                  <AnimatedNumber value={sw.if_away_scores.away_win * 100} decimals={1} suffix="%" />
                </span>
                <span className="text-xs font-medium text-amber-400">
                  +{sw.away_goal_swing_pct.toFixed(1)}% {match.away_short}
                </span>
              </div>
              {hasKoSwing && (
                <div className="text-[11px] font-mono text-[#646B78]">
                  {lang === "vi" ? `Đi tiếp ${match.home_short} còn:` : `${match.home_short} Qualify:`}{" "}
                  <span className="text-[#D1D5DB]">{formatPct(sw.home_qualify_if_away_scores!)}</span>
                </div>
              )}
            </div>
          </div>

          <p className="text-xs text-[#9CA3AF] leading-relaxed">
            {lang === "vi" ? sw.summary_vi : sw.summary_en}
          </p>
        </div>

        {/* Animated Collapsible Tactical Briefing */}
        <AnimatePresence initial={false}>
          {briefingOpen && (
            <motion.div
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: "auto" }}
              exit={{ opacity: 0, height: 0 }}
              transition={{ duration: 0.24, ease: EASE_EDITORIAL }}
              className="overflow-hidden"
            >
              <div className="rounded-xl p-4 surface-subtle space-y-2.5">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-medium text-[#F5F6F8]">
                    {lang === "vi"
                      ? "Bản tóm tắt chiến thuật & bình luận (Markdown)"
                      : "Halftime / Live Tactical Briefing (Markdown)"}
                  </span>
                  <button
                    type="button"
                    id="copy-briefing-btn"
                    onClick={() => void handleCopy("briefing", briefingText)}
                    className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full btn-editorial-ghost text-[11px]"
                  >
                    {copiedId === "briefing" ? (
                      <Check className="w-3 h-3 text-emerald-400" />
                    ) : (
                      <Copy className="w-3 h-3" />
                    )}
                    <span>{copiedId === "briefing" ? "Copied" : "Copy"}</span>
                  </button>
                </div>
                <pre className="text-[11px] text-[#9CA3AF] whitespace-pre-wrap font-mono leading-relaxed max-h-60 overflow-y-auto">
                  {briefingText}
                </pre>
              </div>
            </motion.div>
          )}
        </AnimatePresence>

        {/* On-Air Talking Points — Clean Hairline Feed */}
        <div className="space-y-1">
          <div className="flex items-center gap-2 text-[10px] font-mono uppercase tracking-[0.14em] text-[#646B78] pb-2">
            <span className="w-1.5 h-1.5 rounded-full bg-emerald-400" />
            <span>
              {lang === "vi"
                ? `Thẻ lên sóng tự động (${desk.talking_points.length})`
                : `On-Air Talking Points (${desk.talking_points.length})`}
            </span>
          </div>

          <div className="divide-y divide-white/[0.06]">
            {desk.talking_points.map((tp) => {
              const toneCls = CATEGORY_TONES[tp.category] ?? "text-[#9CA3AF]";
              const script = lang === "vi" ? tp.script_vi : tp.script_en;
              return (
                <div key={tp.id} className="py-3.5 space-y-1.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2.5 min-w-0">
                      <span className={`font-mono text-[10px] uppercase tracking-wider font-medium shrink-0 ${toneCls}`}>
                        {lang === "vi" ? tp.badge_vi : tp.badge_en}
                      </span>
                      <span className="text-xs font-medium text-[#F5F6F8] truncate">
                        {lang === "vi" ? tp.headline_vi : tp.headline_en}
                      </span>
                    </div>
                    <div className="flex items-center gap-2.5 shrink-0">
                      {tp.metric_highlight && (
                        <span className="font-mono text-[11px] text-[#9CA3AF]">
                          {tp.metric_highlight}
                        </span>
                      )}
                      <button
                        type="button"
                        onClick={() => void handleCopy(tp.id, script)}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full btn-editorial-ghost text-[11px]"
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
                  <p className="text-xs text-[#9CA3AF] leading-relaxed">{script}</p>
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
