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
        color: pt.pressure >= 0 ? "#10B981" : "#F97316",
        borderRadius: pt.pressure >= 0 ? [3, 3, 0, 0] : [0, 0, 3, 3],
        opacity: Math.min(1, 0.45 + (Math.abs(pt.pressure) / 100) * 0.55),
      },
    }));

    return {
      backgroundColor: "transparent",
      animationDuration: 220,
      grid: { top: 10, right: 16, bottom: 22, left: 38 },
      tooltip: {
        trigger: "axis",
        backgroundColor: "rgba(11, 17, 29, 0.95)",
        borderColor: "rgba(148, 163, 184, 0.22)",
        textStyle: { color: "#F1F5F9", fontSize: 11 },
        formatter: (params: unknown) => {
          const arr = Array.isArray(params) ? params : [params];
          const item = arr[0] as { value?: [number, number] };
          if (!item?.value) return "";
          const [min, val] = item.value;
          const side = val >= 0 ? homeTeam : awayTeam;
          return `${min}' · <strong>${side}</strong>: ${Math.abs(val).toFixed(0)} pressure`;
        },
      },
      xAxis: {
        type: "value",
        min: 0,
        max: maxAxisMinute,
        interval: 15,
        axisLabel: { color: "#64748B", fontSize: 10, formatter: (v: number) => `${v}'` },
        axisLine: { lineStyle: { color: "rgba(148, 163, 184, 0.16)" } },
        splitLine: { show: false },
      },
      yAxis: {
        type: "value",
        min: -100,
        max: 100,
        interval: 100,
        axisLabel: { show: false },
        splitLine: { lineStyle: { color: "rgba(148, 163, 184, 0.14)" } },
      },
      series: [
        {
          type: "bar",
          barWidth: "70%",
          data: bars,
        },
      ],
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
    <div className="pt-2 border-t border-slate-800/80 space-y-1.5">
      <div className="flex items-center justify-between text-[11px] text-slate-400">
        <span className="font-semibold text-slate-300">{copy.momentumTitle}</span>
        <div className="flex items-center gap-3 font-mono">
          <span className="text-emerald-400">▲ {homeTeam}</span>
          <span className="text-orange-400">▼ {awayTeam}</span>
        </div>
      </div>
      <div
        ref={containerRef}
        id="attack-momentum-wave-chart"
        className="w-full h-[96px]"
      />
    </div>
  );
}
