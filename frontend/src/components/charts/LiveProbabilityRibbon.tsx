"use client";

import React, { useEffect, useMemo, useRef } from "react";
import * as echarts from "echarts";
import { AttackMomentumWave } from "@/components/charts/AttackMomentumWave";
import { EventTimelineMarkers } from "@/components/match/EventTimelineMarkers";
import { t } from "@/lib/i18n";
import { formatMinuteDisplay } from "@/lib/probabilityFormatters";
import { useMatchStore } from "@/store/useMatchStore";
import type { MatchFullStateResponse, MomentumBarPoint } from "@/types/match";

interface LiveProbabilityRibbonProps {
  data: MatchFullStateResponse;
  momentumWave?: MomentumBarPoint[];
}

export function LiveProbabilityRibbon({
  data,
  momentumWave = [],
}: LiveProbabilityRibbonProps) {
  const chartContainerRef = useRef<HTMLDivElement | null>(null);
  const chartInstanceRef = useRef<echarts.ECharts | null>(null);

  const lang = useMatchStore((s) => s.lang);
  const scrubbedMinute = useMatchStore((s) => s.scrubbedMinute);
  const setScrubbedMinute = useMatchStore((s) => s.setScrubbedMinute);
  const activeWhatIf = useMatchStore((s) => s.activeWhatIf);
  const pinWhatIfToCharts = useMatchStore((s) => s.pinWhatIfToCharts);

  const copy = t(lang);
  const { match, ribbon, markers } = data;
  const maxAxisMinute = Math.max(
    match.total_minutes + match.added_time,
    Math.ceil(match.current_minute)
  );

  const option = useMemo<echarts.EChartsOption>(() => {
    const homeSeries = ribbon.map((pt) => [
      pt.minute,
      Number((pt.home_win * 100).toFixed(2)),
    ]);
    const drawSeries = ribbon.map((pt) => [
      pt.minute,
      Number((pt.draw * 100).toFixed(2)),
    ]);
    const awaySeries = ribbon.map((pt) => [
      pt.minute,
      Number((pt.away_win * 100).toFixed(2)),
    ]);

    const ghostPts = activeWhatIf?.ghost_ribbon ?? [];
    const ghostHome = ghostPts.map((pt) => [
      pt.minute,
      Number((pt.home_win * 100).toFixed(2)),
    ]);
    const ghostDraw = ghostPts.map((pt) => [
      pt.minute,
      Number((pt.draw * 100).toFixed(2)),
    ]);
    const ghostAway = ghostPts.map((pt) => [
      pt.minute,
      Number((pt.away_win * 100).toFixed(2)),
    ]);

    const eventMarkLines = markers.map((m) => {
      const mMin = m.event.minute + m.event.added_minute;
      const isRed = m.event.type === "red_card";
      return {
        xAxis: mMin,
        lineStyle: {
          color: isRed ? "rgba(239, 68, 68, 0.65)" : "rgba(226, 232, 240, 0.28)",
          type: isRed ? ("solid" as const) : ("dashed" as const),
          width: isRed ? 1.5 : 1,
        },
        label: {
          show: true,
          position: "end" as const,
          formatter: isRed ? "🟥" : "⚽",
          fontSize: 13,
        },
      };
    });

    if (scrubbedMinute !== null) {
      eventMarkLines.push({
        xAxis: scrubbedMinute,
        lineStyle: {
          color: "#F59E0B",
          type: "solid" as const,
          width: 1.5,
        },
        label: {
          show: true,
          position: "end" as const,
          formatter: `${Math.round(scrubbedMinute)}'`,
          fontSize: 11,
        },
      });
    }

    const series: echarts.SeriesOption[] = [
      {
        name: `${match.home_team} (${copy.homeWin})`,
        type: "line",
        smooth: false,
        showSymbol: false,
        lineStyle: { width: 2.6, color: "#10B981" },
        itemStyle: { color: "#10B981" },
        areaStyle: {
          color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
            { offset: 0, color: "rgba(16, 185, 129, 0.24)" },
            { offset: 1, color: "rgba(16, 185, 129, 0.01)" },
          ]),
        },
        data: homeSeries,
        markLine: {
          symbol: ["none", "none"],
          silent: true,
          data: eventMarkLines,
        },
      },
      {
        name: copy.draw,
        type: "line",
        smooth: false,
        showSymbol: false,
        lineStyle: { width: 2.0, color: "#94A3B8" },
        itemStyle: { color: "#94A3B8" },
        data: drawSeries,
      },
      {
        name: `${match.away_team} (${copy.awayWin})`,
        type: "line",
        smooth: false,
        showSymbol: false,
        lineStyle: { width: 2.6, color: "#F97316" },
        itemStyle: { color: "#F97316" },
        areaStyle: {
          color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
            { offset: 0, color: "rgba(249, 115, 22, 0.22)" },
            { offset: 1, color: "rgba(249, 115, 22, 0.01)" },
          ]),
        },
        data: awaySeries,
      },
    ];

    if (ghostPts.length > 0) {
      series.push(
        {
          name: `${match.home_short} What-If`,
          type: "line",
          showSymbol: false,
          lineStyle: { width: 2.2, type: "dashed", color: "#34D399" },
          itemStyle: { color: "#34D399" },
          data: ghostHome,
        },
        {
          name: `${copy.draw} What-If`,
          type: "line",
          showSymbol: false,
          lineStyle: { width: 1.6, type: "dashed", color: "#CBD5E1" },
          itemStyle: { color: "#CBD5E1" },
          data: ghostDraw,
        },
        {
          name: `${match.away_short} What-If`,
          type: "line",
          showSymbol: false,
          lineStyle: { width: 2.2, type: "dashed", color: "#FB923C" },
          itemStyle: { color: "#FB923C" },
          data: ghostAway,
        }
      );
    }

    return {
      backgroundColor: "transparent",
      animationDuration: 260,
      grid: {
        top: 34,
        right: 16,
        bottom: 30,
        left: 38,
      },
      tooltip: {
        trigger: "axis",
        backgroundColor: "rgba(11, 17, 29, 0.95)",
        borderColor: "rgba(148, 163, 184, 0.22)",
        textStyle: { color: "#F1F5F9", fontSize: 12 },
        valueFormatter: (v) => `${Number(v).toFixed(1)}%`,
      },
      legend: {
        top: 0,
        textStyle: { color: "#94A3B8", fontSize: 11 },
        icon: "roundRect",
        itemWidth: 12,
        itemHeight: 6,
      },
      xAxis: {
        type: "value",
        min: 0,
        max: maxAxisMinute,
        interval: 15,
        axisLabel: {
          color: "#94A3B8",
          fontSize: 11,
          formatter: (val: number) => `${val}'`,
        },
        axisLine: { lineStyle: { color: "rgba(148, 163, 184, 0.2)" } },
        splitLine: { lineStyle: { color: "rgba(148, 163, 184, 0.07)" } },
      },
      yAxis: {
        type: "value",
        min: 0,
        max: 100,
        interval: 25,
        axisLabel: {
          color: "#94A3B8",
          fontSize: 11,
          formatter: "{value}%",
        },
        splitLine: { lineStyle: { color: "rgba(148, 163, 184, 0.08)" } },
      },
      series,
    };
  }, [
    ribbon,
    markers,
    activeWhatIf,
    scrubbedMinute,
    match.home_team,
    match.away_team,
    match.home_short,
    match.away_short,
    maxAxisMinute,
    copy.homeWin,
    copy.draw,
    copy.awayWin,
  ]);

  useEffect(() => {
    const el = chartContainerRef.current;
    if (!el) return;
    const chart = echarts.init(el);
    chartInstanceRef.current = chart;

    const observer = new ResizeObserver(() => {
      chart.resize();
    });
    observer.observe(el);

    return () => {
      observer.disconnect();
      chart.dispose();
      chartInstanceRef.current = null;
    };
  }, []);

  useEffect(() => {
    if (chartInstanceRef.current) {
      chartInstanceRef.current.setOption(option, { notMerge: true });
    }
  }, [option]);

  return (
    <section className="surface-card rounded-2xl p-4 sm:p-5 space-y-3.5">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 className="text-base sm:text-lg font-bold text-white">
            {copy.ribbonTitle}
          </h2>
          <p className="text-xs text-slate-400 mt-0.5">{copy.ribbonSubtitle}</p>
        </div>

        {activeWhatIf && (
          <div className="inline-flex items-center gap-2 px-2.5 py-1 rounded-lg bg-emerald-500/15 border border-emerald-500/30 text-xs text-emerald-300">
            <span>{copy.ghostActive}</span>
            <button
              type="button"
              onClick={() => pinWhatIfToCharts(null)}
              className="underline font-semibold hover:text-white"
            >
              {copy.clearWhatIf}
            </button>
          </div>
        )}
      </div>

      {/* ECharts 3-Line Probability Ribbon */}
      <div
        ref={chartContainerRef}
        id="live-probability-ribbon-chart"
        className="w-full h-[240px] sm:h-[275px]"
      />

      {/* Synchronized Attack Momentum Wave */}
      {momentumWave.length > 0 && (
        <AttackMomentumWave
          wave={momentumWave}
          homeTeam={match.home_team}
          awayTeam={match.away_team}
          maxAxisMinute={maxAxisMinute}
        />
      )}

      {/* Event Timeline Markers & Popover */}
      <EventTimelineMarkers
        markers={markers}
        regularMinutes={match.total_minutes}
      />

      {/* Historical Time Scrubber (0' -> current_minute) */}
      <div className="pt-2 border-t border-slate-800/80 flex flex-wrap items-center justify-between gap-3 text-xs">
        <label className="flex items-center gap-3 flex-1 min-w-[220px]">
          <span className="text-slate-400 whitespace-nowrap font-medium">
            {copy.scrubLabel}
          </span>
          <input
            type="range"
            id="historical-minute-scrubber"
            min={0}
            max={Math.max(1, Math.round(match.current_minute))}
            step={1}
            value={Math.round(scrubbedMinute ?? match.current_minute)}
            onChange={(e) => {
              const val = Number(e.target.value);
              if (Math.abs(val - match.current_minute) < 0.5) {
                setScrubbedMinute(null);
              } else {
                setScrubbedMinute(val);
              }
            }}
            className="pitch-slider flex-1"
          />
          <span className="font-mono font-bold tabular-nums text-white w-12 text-right">
            {formatMinuteDisplay(
              scrubbedMinute ?? match.current_minute,
              match.total_minutes
            )}
          </span>
        </label>

        {scrubbedMinute !== null && (
          <button
            type="button"
            id="reset-scrubber-btn"
            onClick={() => setScrubbedMinute(null)}
            className="px-2.5 py-1 rounded-lg bg-amber-500/20 border border-amber-500/40 text-amber-300 hover:bg-amber-500/30 font-semibold transition"
          >
            {copy.returnToLive}
          </button>
        )}
      </div>
    </section>
  );
}
