"use client";

import React, { useState } from "react";
import { Check, Share2 } from "lucide-react";
import { t } from "@/lib/i18n";
import { formatPct, formatSignedDelta, matchMinuteText } from "@/lib/probabilityFormatters";
import { useMatchStore } from "@/store/useMatchStore";
import type { MatchAnalyticsResponse, MatchFullStateResponse } from "@/types/match";

interface MatchCardExporterProps {
  data: MatchFullStateResponse;
  analytics: MatchAnalyticsResponse | null;
  menuItem?: boolean;
}

export function MatchCardExporter({
  data,
  analytics,
  menuItem = false,
}: MatchCardExporterProps) {
  const lang = useMatchStore((s) => s.lang);
  const copy = t(lang);
  const [exported, setExported] = useState(false);

  const handleExportPng = () => {
    const { match, ribbon, current_query } = data;
    const canvas = document.createElement("canvas");
    const W = 1200;
    const H = 675;
    canvas.width = W;
    canvas.height = H;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    // at most `width` pixels: a smaller font first, then an ellipsis
    const fillFitted = (text: string, x: number, y: number, width: number, size: number) => {
      const font = (px: number) => `700 ${px}px 'Plus Jakarta Sans', system-ui, sans-serif`;
      let px = size;
      for (ctx.font = font(px); px > 24 && ctx.measureText(text).width > width; ctx.font = font(px)) px -= 2;
      let shown = text;
      while (shown.length > 1 && ctx.measureText(shown).width > width) shown = `${shown.slice(0, -2).trimEnd()}…`;
      ctx.fillText(shown, x, y);
    };

    // 1. Background gradient
    const bg = ctx.createLinearGradient(0, 0, W, H);
    bg.addColorStop(0, "#090A0C");
    bg.addColorStop(1, "#11141B");
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, W, H);

    ctx.strokeStyle = "rgba(255,255,255,0.10)";
    ctx.lineWidth = 1.5;
    ctx.strokeRect(24, 24, W - 48, H - 48);

    // 2. Top Header
    ctx.fillStyle = "#10B981";
    ctx.font = "600 20px 'Plus Jakarta Sans', system-ui, sans-serif";
    ctx.fillText("LIVEPROB · TACTICAL MATCH FORECAST", 54, 70);

    ctx.fillStyle = "#9CA3AF";
    ctx.font = "500 18px 'Plus Jakarta Sans', system-ui, sans-serif";
    ctx.textAlign = "right";
    ctx.fillText(
      `${lang === "vi" ? match.league_vi : match.league_en}  ·  ${matchMinuteText(match)}`,
      W - 54,
      70
    );
    ctx.textAlign = "left";

    // 3. Scoreboard
    ctx.fillStyle = "#F5F6F8";
    fillFitted(match.home_team, 54, 140, W / 2 - 54 - 130, 42);

    ctx.textAlign = "center";
    ctx.font = "700 56px 'JetBrains Mono', ui-monospace, monospace";
    ctx.fillText(`${match.state.home_goals} – ${match.state.away_goals}`, W / 2, 144);

    ctx.textAlign = "right";
    fillFitted(match.away_team, W - 54, 140, W / 2 - 54 - 130, 42);
    ctx.textAlign = "left";

    // 4. Stacked Probability Bar
    const probs = current_query.probabilities;
    const barX = 54;
    const barY = 178;
    const barW = W - 108;
    const barH = 12;
    ctx.fillStyle = "#10B981";
    ctx.fillRect(barX, barY, barW * probs.home_win, barH);
    ctx.fillStyle = "rgba(255,255,255,0.32)";
    ctx.fillRect(barX + barW * probs.home_win, barY, barW * probs.draw, barH);
    ctx.fillStyle = "#F59E0B";
    ctx.fillRect(barX + barW * (probs.home_win + probs.draw), barY, barW * probs.away_win, barH);

    ctx.font = "600 20px 'JetBrains Mono', ui-monospace, monospace";
    ctx.fillStyle = "#34D399";
    ctx.fillText(`${match.home_short} ${formatPct(probs.home_win)}`, barX, 224);
    ctx.textAlign = "center";
    ctx.fillStyle = "#E5E7EB";
    ctx.fillText(`DRAW ${formatPct(probs.draw)}`, W / 2, 224);
    ctx.textAlign = "right";
    ctx.fillStyle = "#FBBF24";
    ctx.fillText(`${match.away_short} ${formatPct(probs.away_win)}`, W - 54, 224);
    ctx.textAlign = "left";

    // 5. Win-Probability Ribbon Plot Box
    const plotX = 54;
    const plotY = 250;
    const plotW = W - 108;
    const plotH = 250;
    ctx.fillStyle = "rgba(16,18,22,0.92)";
    ctx.fillRect(plotX, plotY, plotW, plotH);
    ctx.strokeStyle = "rgba(255,255,255,0.08)";
    ctx.strokeRect(plotX, plotY, plotW, plotH);

    for (const frac of [0.25, 0.5, 0.75]) {
      const y = plotY + plotH * (1 - frac);
      ctx.beginPath();
      ctx.moveTo(plotX, y);
      ctx.lineTo(plotX + plotW, y);
      ctx.strokeStyle = "rgba(255,255,255,0.06)";
      ctx.stroke();
    }

    const maxMin = Math.max(match.total_minutes + match.added_time, match.current_minute);
    const drawCurve = (key: "home_win" | "draw" | "away_win", color: string, width: number) => {
      if (ribbon.length < 2) return;
      ctx.beginPath();
      ribbon.forEach((pt, idx) => {
        const px = plotX + (pt.minute / maxMin) * plotW;
        const py = plotY + plotH * (1 - pt[key]);
        if (idx === 0) ctx.moveTo(px, py);
        else ctx.lineTo(px, py);
      });
      ctx.strokeStyle = color;
      ctx.lineWidth = width;
      ctx.stroke();
    };
    drawCurve("home_win", "#10B981", 3.2);
    drawCurve("draw", "rgba(255,255,255,0.38)", 2.0);
    drawCurve("away_win", "#F59E0B", 3.2);

    // 6. Bottom Insights Strip (#1 FT Exact Score + Top 3 + Probability MVP)
    const footY = 542;
    ctx.fillStyle = "#646B78";
    ctx.font = "600 15px 'JetBrains Mono', ui-monospace, monospace";
    const bestFt = current_query.scoreline_prediction?.most_likely_score;
    const topLabel = bestFt
      ? `#1 FT ${bestFt.score} (${formatPct(bestFt.probability)}) · TOP EXACT SCORES`
      : "TOP EXACT SCORES (11×11 MATRIX)";
    ctx.fillText(topLabel, 54, footY);

    ctx.fillStyle = "#F5F6F8";
    ctx.font = "600 21px 'JetBrains Mono', ui-monospace, monospace";
    const topStr = current_query.top_exact_scores
      .slice(0, 3)
      .map((s) => `${s.score} (${formatPct(s.probability)})`)
      .join("   ·   ");
    ctx.fillText(topStr, 54, footY + 36);

    if (analytics?.mvp) {
      ctx.textAlign = "right";
      ctx.fillStyle = "#FBBF24";
      ctx.font = "600 15px 'JetBrains Mono', ui-monospace, monospace";
      ctx.fillText("PROBABILITY MVP (WPA)", W - 54, footY);
      ctx.fillStyle = "#F5F6F8";
      ctx.font = "600 21px 'Plus Jakarta Sans', system-ui, sans-serif";
      ctx.fillText(
        `${analytics.mvp.player}  (${formatSignedDelta(analytics.mvp.total_wpa)})`,
        W - 54,
        footY + 36
      );
      ctx.textAlign = "left";
    }

    const link = document.createElement("a");
    link.download = `liveprob-${match.home_short}-${match.away_short}-${Math.round(match.current_minute)}m.png`;
    link.href = canvas.toDataURL("image/png");
    link.click();

    setExported(true);
    setTimeout(() => setExported(false), 2500);
  };

  return (
    <button
      type="button"
      id="export-match-card-png-btn"
      onClick={handleExportPng}
      className={
        menuItem
          ? "w-full flex items-center gap-2.5 px-3 py-2 rounded-xl text-xs text-[#E5E7EB] hover:bg-white/[0.06] transition text-left font-medium"
          : "inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full btn-editorial-ghost text-xs font-medium"
      }
    >
      {exported ? (
        <Check className="w-3.5 h-3.5 text-emerald-400" />
      ) : (
        <Share2 className="w-3.5 h-3.5 text-[#9CA3AF]" />
      )}
      <span>{exported ? "PNG Saved" : copy.sharePngBtn}</span>
    </button>
  );
}
