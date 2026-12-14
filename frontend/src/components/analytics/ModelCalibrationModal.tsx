"use client";

import React, { useEffect, useRef, useState } from "react";
import * as echarts from "echarts";
import { X } from "lucide-react";
import { AnimatedNumber, MotionModal } from "@/components/motion/MotionPrimitives";
import { fetchModelCalibration } from "@/lib/apiClient";
import { formatCount, formatMetric } from "@/lib/probabilityFormatters";
import { useMatchStore } from "@/store/useMatchStore";
import type { ModelCalibrationReport } from "@/types/match";

interface ModelCalibrationModalProps {
  open: boolean;
  onClose: () => void;
}

export function ModelCalibrationModal({ open, onClose }: ModelCalibrationModalProps) {
  const lang = useMatchStore((s) => s.lang);
  const [report, setReport] = useState<ModelCalibrationReport | null>(null);
  const chartRef = useRef<HTMLDivElement | null>(null);
  const chartInst = useRef<echarts.ECharts | null>(null);

  useEffect(() => {
    if (!open) return;
    let active = true;
    void fetchModelCalibration()
      .then((res) => {
        if (active) setReport(res);
      })
      .catch((err: unknown) => console.warn("Model calibration report failed to load.", err));
    return () => {
      active = false;
    };
  }, [open]);

  useEffect(() => {
    if (!open || !report || !chartRef.current) return;
    const timer = setTimeout(() => {
      if (!chartRef.current) return;
      if (!chartInst.current) {
        chartInst.current = echarts.init(chartRef.current);
      }
      const pts = report.reliability_bins.map((b) => [
        Number((b.predicted_mean * 100).toFixed(1)),
        Number((b.observed_freq * 100).toFixed(1)),
        b.count,
      ]);
      chartInst.current.setOption({
        backgroundColor: "transparent",
        animationDuration: 420,
        tooltip: {
          trigger: "item",
          backgroundColor: "rgba(13, 15, 19, 0.96)",
          borderColor: "rgba(255, 255, 255, 0.12)",
          textStyle: { color: "#F5F6F8", fontSize: 11 },
          formatter: (p: { value: [number, number, number] }) =>
            Array.isArray(p.value) && p.value.length >= 3
              ? `Predicted: ${p.value[0]}%<br/>Observed: ${p.value[1]}% (n=${p.value[2]})`
              : "",
        },
        grid: { top: 20, left: 38, right: 16, bottom: 30 },
        xAxis: {
          type: "value",
          min: 0,
          max: 100,
          name: lang === "vi" ? "Dự báo (%)" : "Predicted (%)",
          nameLocation: "middle",
          nameGap: 20,
          nameTextStyle: { color: "#646B78", fontSize: 10 },
          axisLabel: { color: "#646B78", fontSize: 10 },
          axisLine: { lineStyle: { color: "rgba(255,255,255,0.08)" } },
          splitLine: { lineStyle: { color: "rgba(255,255,255,0.05)" } },
        },
        yAxis: {
          type: "value",
          min: 0,
          max: 100,
          axisLabel: { color: "#646B78", fontSize: 10 },
          splitLine: { lineStyle: { color: "rgba(255,255,255,0.05)" } },
        },
        series: [
          {
            name: "Ideal 45°",
            type: "line",
            symbol: "none",
            lineStyle: { type: "dashed", color: "rgba(255,255,255,0.2)", width: 1 },
            data: [
              [0, 0],
              [100, 100],
            ],
          },
          {
            name: "StatsBomb holdout",
            type: "line",
            symbol: "circle",
            symbolSize: 7,
            lineStyle: { color: "#10B981", width: 2 },
            itemStyle: { color: "#10B981" },
            data: pts,
          },
        ],
      });
    }, 60);

    const onResize = () => chartInst.current?.resize();
    window.addEventListener("resize", onResize);
    return () => {
      clearTimeout(timer);
      window.removeEventListener("resize", onResize);
    };
  }, [open, report, lang]);

  useEffect(() => {
    if (!open && chartInst.current) {
      chartInst.current.dispose();
      chartInst.current = null;
    }
  }, [open]);

  return (
    <MotionModal open={open} onClose={onClose} id="model-calibration-modal" maxWidthClass="max-w-3xl">
      <div className="space-y-6">
        <div className="flex items-start justify-between gap-4">
          <div>
            <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-[#646B78]">
              Hudl / StatsBomb Open Data · {formatCount(report?.dataset_summary?.total_matches)}{" "}
              {lang === "vi" ? "trận" : "matches"} ·{" "}
              {formatCount(report?.dataset_summary?.total_shots_fitted)}{" "}
              {lang === "vi" ? "cú sút" : "shots"}
            </p>
            <h2 className="text-lg font-semibold tracking-tight text-[#F5F6F8] mt-1">
              {lang === "vi"
                ? "Hiệu chỉnh & Kiểm định tỉ số chính xác"
                : "Empirical Calibration & Exact Scoreline Validation"}
            </h2>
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

        {!report ? (
          <div className="py-12 text-center text-xs text-[#646B78] font-mono">
            Loading StatsBomb calibration report...
          </div>
        ) : (
          <div className="space-y-6 text-xs">
            {/* KPI grid */}
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-4 py-4 hairline-t hairline-b font-mono tabular-nums">
              <div>
                <div className="text-[10px] font-sans uppercase tracking-wider text-[#646B78]">
                  {lang === "vi" ? "Tỉ số In-Play (Top 1 / 3)" : "In-Play Exact (Top 1 / 3)"}
                </div>
                <div className="text-lg font-medium text-[#F5F6F8] mt-1">
                  <AnimatedNumber value={report.exact_score_top1_inplay_pct} decimals={1} suffix="%" />
                  <span className="text-[#4B5260] mx-1">/</span>
                  <span className="text-emerald-400">
                    <AnimatedNumber value={report.exact_score_top3_inplay_pct} decimals={1} suffix="%" />
                  </span>
                </div>
                <div className="text-[10px] text-[#646B78] mt-0.5">
                  Goal MAE {formatMetric(report.goal_mae_inplay, 2)} · Top-1 Pré {formatMetric(report.exact_score_top1_prematch_pct, 1, 1, "%")}
                </div>
              </div>

              <div>
                <div className="text-[10px] font-sans uppercase tracking-wider text-[#646B78]">
                  1X2 ROC-AUC / Macro F1
                </div>
                <div className="text-lg font-medium text-emerald-400 mt-1">
                  {formatMetric(report.macro_roc_auc_overall, 3)}
                  <span className="text-[#4B5260] mx-1">/</span>
                  <span className="text-[#F5F6F8]">
                    {formatMetric(report.macro_f1_overall, 3)}
                  </span>
                </div>
                <div className="text-[10px] text-[#646B78] mt-0.5">
                  In-Play AUC {formatMetric(report.macro_roc_auc_inplay, 3)} · F1 {formatMetric(report.macro_f1_inplay, 3)}
                </div>
              </div>

              <div>
                <div className="text-[10px] font-sans uppercase tracking-wider text-[#646B78]">
                  RPS · Brier · ECE
                </div>
                <div className="text-lg font-medium text-amber-400 mt-1">
                  {formatMetric(report.rps_overall, 3)}{" "}
                  <span className="text-[#646B78] text-sm">· {formatMetric(report.multiclass_brier, 3)}</span>
                </div>
                <div className="text-[10px] text-[#646B78] mt-0.5">
                  ECE {formatMetric(report.calibration_ece, 2, 100, "%")} · ρ = {formatMetric(report.dixon_coles_rho, 3)}
                </div>
              </div>

              <div>
                <div className="text-[10px] font-sans uppercase tracking-wider text-[#646B78]">
                  Shot xG (ROC / PR-AUC)
                </div>
                <div className="text-lg font-medium text-emerald-400 mt-1">
                  {formatMetric(report.shot_xg_roc_auc, 3)}
                  <span className="text-[#4B5260] mx-1">/</span>
                  <span className="text-[#D1D5DB]">{formatMetric(report.shot_xg_pr_auc, 3)}</span>
                </div>
                <div className="text-[10px] text-[#646B78] mt-0.5">
                  F1-Max {formatMetric(report.shot_xg_f1_max, 3)} · Brier {formatMetric(report.shot_xg_brier, 4)}
                </div>
              </div>
            </div>

            {/* Reliability Diagram + Checkpoint Table */}
            <div className="grid grid-cols-1 md:grid-cols-12 gap-6 items-start">
              <div className="md:col-span-6 space-y-2">
                <div className="text-xs font-medium text-[#D1D5DB]">
                  {lang === "vi"
                    ? `Đường cong độ tin cậy (${formatCount(report.dataset_summary.test_matches)} trận holdout: Euro/Copa 2024 + AFCON + UCL, dùng lại từ v3 nên chỉ để tham khảo)`
                    : `Reliability (${formatCount(report.dataset_summary.test_matches)} holdout matches, reused since v3: indicative)`}
                </div>
                <div ref={chartRef} className="w-full h-52" />
              </div>

              <div className="md:col-span-6 space-y-2">
                <div className="text-xs font-medium text-[#D1D5DB]">
                  {lang === "vi"
                    ? "Độ chính xác theo phút thi đấu"
                    : "Exact Scoreline Accuracy by Match Minute"}
                </div>
                <table className="w-full text-left font-mono text-[11px] tabular-nums">
                  <thead>
                    <tr className="text-[#646B78] hairline-b">
                      <th className="py-2 font-normal">{lang === "vi" ? "Phút" : "Min"}</th>
                      <th className="py-2 font-normal">Top-1</th>
                      <th className="py-2 font-normal">Top-3</th>
                      <th className="py-2 font-normal">MAE</th>
                      <th className="py-2 font-normal text-right">Brier</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-white/[0.05]">
                    {report.checkpoint_accuracy.map((ck) => (
                      <tr key={ck.minute} className="text-[#D1D5DB]">
                        <td className="py-2 text-[#F5F6F8] font-medium">{ck.minute}&apos;</td>
                        <td className="py-2 text-emerald-400">{formatMetric(ck.top1_exact_pct, 1, 1, "%")}</td>
                        <td className="py-2 text-[#F5F6F8]">{formatMetric(ck.top3_exact_pct, 1, 1, "%")}</td>
                        <td className="py-2">{formatMetric(ck.goal_mae, 2)}</td>
                        <td className="py-2 text-right text-[#646B78]">{formatMetric(ck.brier, 3)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        )}
      </div>
    </MotionModal>
  );
}
