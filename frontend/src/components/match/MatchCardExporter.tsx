"use client";

import React, { useState } from "react";
import { Check, Share2 } from "lucide-react";
import { t } from "@/lib/i18n";
import { formatMinuteDisplay, formatPct, formatSignedDelta } from "@/lib/probabilityFormatters";
import { useMatchStore } from "@/store/useMatchStore";
import type { MatchAnalyticsResponse, MatchFullStateResponse } from "@/types/match";

interface MatchCardExporterProps {
  data: MatchFullStateResponse;
  analytics: MatchAnalyticsResponse | null;
}

export function MatchCardExporter({ data, analytics }: MatchCardExporterProps) {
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

    // 1. Background Deep Pitch Gradient
    const bg = ctx.createLinearGradient(0, 0, W, H);
    bg.addColorStop(0, "#070B12");
    bg.addColorStop(1, "#0E1728");
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, W, H);

    // Subtle card border
    ctx.strokeStyle = "rgba(148,163,184,0.22)";
    ctx.lineWidth = 2;
    ctx.strokeRect(24, 24, W - 48, H - 48);

    // 2. Top Header
    ctx.fillStyle = "#10B981";
    ctx.font = "bold 22px Inter, system-ui, sans-serif";
    ctx.fillText("LIVEPROB PRO · MATCH ANALYTICS CARD", 54, 70);

    ctx.fillStyle = "#94A3B8";
    ctx.font = "500 18px Inter, system-ui, sans-serif";
    ctx.textAlign = "right";
    ctx.fillText(
      `${lang === "vi" ? match.league_vi : match.league_en}  ·  ${formatMinuteDisplay(match.current_minute, match.total_minutes)}`,
      W - 54,
      70
    );
    ctx.textAlign = "left";

    // 3. Scoreboard
    ctx.fillStyle = "#F8FAFC";
    ctx.font = "800 42px Inter, system-ui, sans-serif";
    ctx.fillText(match.home_team, 54, 140);

    ctx.textAlign = "center";
    ctx.font = "800 56px ui-monospace, monospace";
    ctx.fillText(`${match.state.home_goals} – ${match.state.away_goals}`, W / 2, 144);

    ctx.textAlign = "right";
    ctx.font = "800 42px Inter, system-ui, sans-serif";
    ctx.fillText(match.away_team, W - 54, 140);
    ctx.textAlign = "left";

    // 4. Stacked Probability Bar
    const probs = current_query.probabilities;
    const barX = 54;
    const barY = 175;
    const barW = W - 108;
    const barH = 18;
    ctx.fillStyle = "#10B981";
    ctx.fillRect(barX, barY, barW * probs.home_win, barH);
    ctx.fillStyle = "#94A3B8";
    ctx.fillRect(barX + barW * probs.home_win, barY, barW * probs.draw, barH);
    ctx.fillStyle = "#F97316";
    ctx.fillRect(barX + barW * (probs.home_win + probs.draw), barY, barW * probs.away_win, barH);

    ctx.font = "700 20px ui-monospace, monospace";
    ctx.fillStyle = "#34D399";
    ctx.fillText(`${match.home_short} ${formatPct(probs.home_win)}`, barX, 224);
    ctx.textAlign = "center";
    ctx.fillStyle = "#CBD5E1";
    ctx.fillText(`DRAW ${formatPct(probs.draw)}`, W / 2, 224);
    ctx.textAlign = "right";
    ctx.fillStyle = "#FB923C";
    ctx.fillText(`${match.away_short} ${formatPct(probs.away_win)}`, W - 54, 224);
    ctx.textAlign = "left";

    // 5. Win-Probability Ribbon Plot Box
    const plotX = 54;
    const plotY = 250;
    const plotW = W - 108;
    const plotH = 250;
    ctx.fillStyle = "rgba(11,17,29,0.85)";
    ctx.fillRect(plotX, plotY, plotW, plotH);
    ctx.strokeStyle = "rgba(148,163,184,0.16)";
    ctx.strokeRect(plotX, plotY, plotW, plotH);

    // Gridlines
    for (const frac of [0.25, 0.5, 0.75]) {
      const y = plotY + plotH * (1 - frac);
      ctx.beginPath();
      ctx.moveTo(plotX, y);
      ctx.lineTo(plotX + plotW, y);
      ctx.strokeStyle = "rgba(148,163,184,0.1)";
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
    drawCurve("home_win", "#10B981", 3.5);
    drawCurve("draw", "#94A3B8", 2.2);
    drawCurve("away_win", "#F97316", 3.5);

    // 6. Bottom Insights Strip (Top 3 Exact Scores + Probability MVP)
    const footY = 540;
    ctx.fillStyle = "#94A3B8";
    ctx.font = "600 16px Inter, system-ui, sans-serif";
    ctx.fillText("TOP EXACT SCORES (11×11 MATRIX)", 54, footY);

    ctx.fillStyle = "#F8FAFC";
    ctx.font = "700 22px ui-monospace, monospace";
    const topStr = current_query.top_exact_scores
      .slice(0, 3)
      .map((s) => `${s.score} (${formatPct(s.probability)})`)
      .join("   ·   ");
    ctx.fillText(topStr, 54, footY + 36);

    if (analytics?.mvp) {
      ctx.textAlign = "right";
      ctx.fillStyle = "#F59E0B";
      ctx.font = "600 16px Inter, system-ui, sans-serif";
      ctx.fillText("PROBABILITY MVP (WPA)", W - 54, footY);
      ctx.fillStyle = "#F8FAFC";
      ctx.font = "700 22px Inter, system-ui, sans-serif";
      ctx.fillText(
        `${analytics.mvp.player}  (${formatSignedDelta(analytics.mvp.total_wpa)})`,
        W - 54,
        footY + 36
      );
      ctx.textAlign = "left";
    }

    // Trigger PNG Download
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
      className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg surface-subtle text-slate-200 hover:text-white hover:border-emerald-500/40 transition font-semibold text-xs"
    >
      {exported ? (
        <Check className="w-3.5 h-3.5 text-emerald-400" />
      ) : (
        <Share2 className="w-3.5 h-3.5 text-emerald-400" />
      )}
      <span>{exported ? "PNG Saved!" : copy.sharePngBtn}</span>
    </button>
  );
}
