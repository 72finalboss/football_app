"use client";

import React, { useCallback, useEffect, useMemo, useRef } from "react";
import * as echarts from "echarts";
import { AttackMomentumWave } from "@/components/charts/AttackMomentumWave";
import { EventTimelineMarkers } from "@/components/match/EventTimelineMarkers";
import type { PlaybackAction } from "@/lib/apiClient";
import { t } from "@/lib/i18n";
import { formatMinuteDisplay } from "@/lib/probabilityFormatters";
import { useMatchStore } from "@/store/useMatchStore";
import type { MatchFullStateResponse, MomentumBarPoint } from "@/types/match";

interface LiveProbabilityRibbonProps {
  data: MatchFullStateResponse;
  momentumWave?: MomentumBarPoint[];
  /** playback of a match played on this device: letting go of the slider moves the match there. null for a server
   * match (read-only): the slider only previews an earlier minute */
  onControl?: ((action: PlaybackAction, opts?: { minute?: number; speed?: number }) => Promise<void>) | null;
}

export function LiveProbabilityRibbon({
  data,
  momentumWave = [],
  onControl = null,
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
    const homeSeries = ribbon.map((pt) => [pt.minute, Number((pt.home_win * 100).toFixed(2))]);
    const drawSeries = ribbon.map((pt) => [pt.minute, Number((pt.draw * 100).toFixed(2))]);
    const awaySeries = ribbon.map((pt) => [pt.minute, Number((pt.away_win * 100).toFixed(2))]);

    const ghostPts = activeWhatIf?.ghost_ribbon ?? [];
    const ghostHome = ghostPts.map((pt) => [pt.minute, Number((pt.home_win * 100).toFixed(2))]);
    const ghostDraw = ghostPts.map((pt) => [pt.minute, Number((pt.draw * 100).toFixed(2))]);
    const ghostAway = ghostPts.map((pt) => [pt.minute, Number((pt.away_win * 100).toFixed(2))]);

    const eventMarkLines = markers.map((m) => {
      const mMin = m.event.minute + m.event.added_minute;
      const isRed = m.event.type === "red_card";
      return {
        xAxis: mMin,
        lineStyle: {
          color: isRed ? "rgba(244, 63, 94, 0.55)" : "rgba(255, 255, 255, 0.16)",
          type: isRed ? ("solid" as const) : ("dashed" as const),
          width: 1,
        },
        label: {
          show: true,
          position: "end" as const,
          formatter: isRed ? "RC" : "G",
          color: isRed ? "#FB7185" : "#9CA3AF",
          fontFamily: "JetBrains Mono, monospace",
          fontSize: 10,
        },
      };
    });

    if (scrubbedMinute !== null) {
      eventMarkLines.push({
        xAxis: scrubbedMinute,
        lineStyle: {
          color: "#F5F6F8",
          type: "solid" as const,
          width: 1.2,
        },
        label: {
          show: true,
          position: "end" as const,
          formatter: `${Math.round(scrubbedMinute)}'`,
          color: "#F5F6F8",
          fontFamily: "JetBrains Mono, monospace",
          fontSize: 10,
        },
      });
    }

    const series: echarts.SeriesOption[] = [
      {
        id: "home",
        name: match.home_team,
        type: "line",
        smooth: false,
        showSymbol: false,
        lineStyle: { width: 2.2, color: "#10B981" },
        itemStyle: { color: "#10B981" },
        areaStyle: {
          color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
            { offset: 0, color: "rgba(16, 185, 129, 0.16)" },
            { offset: 1, color: "rgba(16, 185, 129, 0.0)" },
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
        id: "draw",
        name: copy.draw,
        type: "line",
        smooth: false,
        showSymbol: false,
        lineStyle: { width: 1.6, color: "rgba(255, 255, 255, 0.42)" },
        itemStyle: { color: "#9CA3AF" },
        data: drawSeries,
      },
      {
        id: "away",
        name: match.away_team,
        type: "line",
        smooth: false,
        showSymbol: false,
        lineStyle: { width: 2.2, color: "#F59E0B" },
        itemStyle: { color: "#F59E0B" },
        areaStyle: {
          color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
            { offset: 0, color: "rgba(245, 158, 11, 0.14)" },
            { offset: 1, color: "rgba(245, 158, 11, 0.0)" },
          ]),
        },
        data: awaySeries,
      },
    ];

    if (ghostPts.length > 0) {
      series.push(
        {
          id: "whatif-home",
          name: `${match.home_short} What-If`,
          type: "line",
          showSymbol: false,
          lineStyle: { width: 1.8, type: "dashed", color: "#34D399" },
          itemStyle: { color: "#34D399" },
          data: ghostHome,
        },
        {
          id: "whatif-draw",
          name: `${copy.draw} What-If`,
          type: "line",
          showSymbol: false,
          lineStyle: { width: 1.4, type: "dashed", color: "rgba(255,255,255,0.65)" },
          itemStyle: { color: "#D1D5DB" },
          data: ghostDraw,
        },
        {
          id: "whatif-away",
          name: `${match.away_short} What-If`,
          type: "line",
          showSymbol: false,
          lineStyle: { width: 1.8, type: "dashed", color: "#FBBF24" },
          itemStyle: { color: "#FBBF24" },
          data: ghostAway,
        }
      );
    }

    return {
      backgroundColor: "transparent",
      animationDuration: 320,
      animationEasing: "cubicOut",
      grid: { top: 32, right: 12, bottom: 26, left: 36 },
      tooltip: {
        trigger: "axis",
        backgroundColor: "rgba(13, 15, 19, 0.96)",
        borderColor: "rgba(255, 255, 255, 0.12)",
        textStyle: { color: "#F5F6F8", fontSize: 11 },
        valueFormatter: (v) => `${Number(v).toFixed(1)}%`,
      },
      legend: {
        top: 0,
        left: 0,
        textStyle: { color: "#9CA3AF", fontSize: 11 },
        icon: "circle",
        itemWidth: 7,
        itemHeight: 7,
        itemGap: 14,
      },
      xAxis: {
        type: "value",
        min: 0,
        max: maxAxisMinute,
        interval: 15,
        axisLabel: {
          color: "#646B78",
          fontSize: 10,
          formatter: (val: number) => `${val}'`,
        },
        axisLine: { lineStyle: { color: "rgba(255, 255, 255, 0.08)" } },
        splitLine: { lineStyle: { color: "rgba(255, 255, 255, 0.035)" } },
      },
      yAxis: {
        type: "value",
        min: 0,
        max: 100,
        interval: 25,
        axisLabel: { color: "#646B78", fontSize: 10, formatter: "{value}%" },
        splitLine: { lineStyle: { color: "rgba(255, 255, 255, 0.045)" } },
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
    copy.draw,
  ]);

  const showProMetrics = useMatchStore((s) => s.showProMetrics);
  const isScrubbingRef = useRef(false);
  const scrubberRef = useRef<HTMLInputElement | null>(null);
  const scrubMaxMinute =
    onControl || match.status === "ft"
      ? maxAxisMinute
      : Math.max(1, Math.round(match.current_minute));

  const seekTo = useCallback(
    (minute: number) => {
      if (onControl && useMatchStore.getState().scrubbedMinute !== null) void onControl("seek", { minute });
    },
    [onControl]
  );

  // the browser's own "change" (React's onChange is its "input"): the slider was let go of, or moved by a key
  useEffect(() => {
    const el = scrubberRef.current;
    if (!el) return;
    const onRelease = () => seekTo(Number(el.value));
    el.addEventListener("change", onRelease);
    return () => el.removeEventListener("change", onRelease);
  }, [seekTo]);

  useEffect(() => {
    const el = chartContainerRef.current;
    if (!el) return;
    const chart = echarts.init(el);
    chartInstanceRef.current = chart;
    const observer = new ResizeObserver(() => chart.resize());
    observer.observe(el);
    return () => {
      observer.disconnect();
      chart.dispose();
      chartInstanceRef.current = null;
    };
  }, []);

  useEffect(() => {
    if (chartInstanceRef.current) {
      chartInstanceRef.current.setOption(
        {
          ...option,
          animation: !isScrubbingRef.current,
          animationDurationUpdate: isScrubbingRef.current ? 0 : 220,
        },
        // series not in the new option leave the chart (a cleared What-If)
        { replaceMerge: ["series"], lazyUpdate: true }
      );
    }
  }, [option]);

  return (
    <section className="surface-card rounded-2xl p-5 sm:p-6 space-y-5">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-[#646B78]">
            {showProMetrics
              ? `0' → ${maxAxisMinute}' Trajectory & Event Momentum`
              : `0' → ${maxAxisMinute}' Win Chance Timeline`}
          </p>
          <h2 className="text-base sm:text-lg font-semibold tracking-tight text-[#F5F6F8] mt-0.5">
            {showProMetrics
              ? copy.ribbonTitle
              : lang === "vi"
              ? "Diễn biến cơ hội thắng theo phút"
              : "Win Probability Timeline"}
          </h2>
        </div>

        {activeWhatIf && (
          <div className="inline-flex items-center gap-2.5 text-xs">
            <span className="font-mono text-[11px] text-emerald-400">{copy.ghostActive}</span>
            <button
              type="button"
              onClick={() => pinWhatIfToCharts(null)}
              className="text-[11px] text-[#9CA3AF] hover:text-white underline underline-offset-4"
            >
              {copy.clearWhatIf}
            </button>
          </div>
        )}
      </div>

      <div
        ref={chartContainerRef}
        id="live-probability-ribbon-chart"
        className="w-full h-[245px] sm:h-[285px]"
      />

      {momentumWave.length > 0 && showProMetrics && (
        <AttackMomentumWave
          wave={momentumWave}
          homeTeam={match.home_team}
          awayTeam={match.away_team}
          maxAxisMinute={maxAxisMinute}
        />
      )}

      <EventTimelineMarkers
        markers={markers}
        regularMinutes={match.total_minutes}
        onPick={() => {
          // a playing match would run on behind the minute shown
          if (match.status === "live") void onControl?.("pause");
        }}
      />

      <div className="pt-3.5 hairline-t flex flex-wrap items-center justify-between gap-3 text-xs">
        <label className="flex items-center gap-3 flex-1 min-w-[220px]">
          <span className="text-[#646B78] whitespace-nowrap font-mono text-[11px] uppercase tracking-wider">
            {copy.scrubLabel}
          </span>
          <input
            type="range"
            id="historical-minute-scrubber"
            ref={scrubberRef}
            min={0}
            max={scrubMaxMinute}
            step={0.5}
            value={scrubbedMinute ?? Math.min(scrubMaxMinute, match.current_minute)}
            onPointerDown={() => {
              isScrubbingRef.current = true;
            }}
            onPointerUp={(e) => {
              isScrubbingRef.current = false;
              seekTo(Number(e.currentTarget.value)); // dragged and brought back: the browser reports no change
            }}
            onChange={(e) => {
              const val = Number(e.target.value);
              if (
                !onControl &&
                match.status !== "ft" &&
                Math.abs(val - match.current_minute) < 0.5
              ) {
                setScrubbedMinute(null);
              } else {
                setScrubbedMinute(val);
              }
            }}
            className="pitch-slider flex-1"
          />
          <span className="font-mono font-medium tabular-nums text-[#F5F6F8] w-12 text-right">
            {formatMinuteDisplay(scrubbedMinute ?? match.current_minute, match.total_minutes)}
          </span>
        </label>

        {/* beside the slider its place is kept: appearing mid-drag, it would narrow the slider under the pointer */}
        <button
          type="button"
          id="reset-scrubber-btn"
          onClick={() => setScrubbedMinute(null)}
          className={`px-3 py-1 rounded-full btn-editorial-ghost text-[11px] text-amber-400 ${
            scrubbedMinute === null ? "hidden sm:block sm:invisible" : ""
          }`}
        >
          {copy.returnToLive}
        </button>
      </div>
    </section>
  );
}
