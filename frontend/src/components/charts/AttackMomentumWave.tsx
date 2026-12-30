"use client";

import React, { useEffect, useMemo, useRef } from "react";
import * as echarts from "echarts";
import { t } from "@/lib/i18n";
import { useMatchStore } from "@/store/useMatchStore";
import type { MomentumBarPoint } from "@/types/match";

interface AttackMomentumWaveProps {
  wave: MomentumBarPoint[];
  homeTeam: string;
  awayTeam: string;
  maxAxisMinute: number;
}

export function AttackMomentumWave({
  wave,
  homeTeam,
  awayTeam,
  maxAxisMinute,
}: AttackMomentumWaveProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<echarts.ECharts | null>(null);
  const lang = useMatchStore((s) => s.lang);
  const copy = t(lang);

  const option = useMemo<echarts.EChartsOption>(() => {
    const bars = wave.map((pt) => ({
      value: [pt.minute, pt.pressure],
      itemStyle: {
        color: pt.pressure >= 0 ? "#10B981" : "#F59E0B",
        borderRadius: pt.pressure >= 0 ? [2, 2, 0, 0] : [0, 0, 2, 2],
        opacity: Math.min(0.95, 0.35 + (Math.abs(pt.pressure) / 100) * 0.6),
      },
    }));

    return {
      backgroundColor: "transparent",
      animationDuration: 260,
      grid: { top: 8, right: 12, bottom: 20, left: 36 },
      tooltip: {
        trigger: "axis",
        backgroundColor: "rgba(13, 15, 19, 0.96)",
        borderColor: "rgba(255, 255, 255, 0.12)",
        textStyle: { color: "#F5F6F8", fontSize: 11 },
        formatter: (params: unknown) => {
          const arr = Array.isArray(params) ? params : [params];
          const item = arr[0] as { value?: [number, number] };
          if (!item?.value) return "";
          const [min, val] = item.value;
          // the hint is HTML, and a custom match's team names are whatever its user typed
          const side = echarts.format.encodeHTML(val >= 0 ? homeTeam : awayTeam);
          return `${min}' · <strong>${side}</strong>: ${Math.abs(val).toFixed(0)} pressure`;
        },
      },
      xAxis: {
        type: "value",
        min: 0,
        max: maxAxisMinute,
        interval: 15,
        axisLabel: { color: "#646B78", fontSize: 10, formatter: (v: number) => `${v}'` },
        axisLine: { lineStyle: { color: "rgba(255, 255, 255, 0.07)" } },
        splitLine: { show: false },
      },
      yAxis: {
        type: "value",
        min: -100,
        max: 100,
        interval: 100,
        axisLabel: { show: false },
        splitLine: { lineStyle: { color: "rgba(255, 255, 255, 0.06)" } },
      },
      series: [{ type: "bar", barWidth: "65%", data: bars }],
    };
  }, [wave, homeTeam, awayTeam, maxAxisMinute]);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const chart = echarts.init(el);
    chartRef.current = chart;
    const obs = new ResizeObserver(() => chart.resize());
    obs.observe(el);
    return () => {
      obs.disconnect();
      chart.dispose();
      chartRef.current = null;
    };
  }, []);

  useEffect(() => {
    if (chartRef.current) {
      chartRef.current.setOption(option, { notMerge: true });
    }
  }, [option]);

  return (
    <div className="pt-3.5 hairline-t space-y-1.5">
      <div className="flex items-center justify-between text-[11px]">
        <span className="font-mono uppercase tracking-[0.12em] text-[#646B78]">
          {copy.momentumTitle}
        </span>
        <div className="flex items-center gap-3 font-mono text-[10px]">
          <span className="text-emerald-400">▲ {homeTeam}</span>
          <span className="text-amber-400">▼ {awayTeam}</span>
        </div>
      </div>
      <div
        ref={containerRef}
        id="attack-momentum-wave-chart"
        className="w-full h-[88px]"
      />
    </div>
  );
}
