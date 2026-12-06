"use client";

import React, { useEffect, useRef, useState } from "react";
import * as echarts from "echarts";
import { Award, CheckCircle2, Database, X } from "lucide-react";
import { fetchModelCalibration } from "@/lib/apiClient";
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
    void fetchModelCalibration().then((res) => {
      if (active) setReport(res);
    });
    return () => {
      active = false;
    };
  }, [open]);

  useEffect(() => {
    if (!open || !report || !chartRef.current) return;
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
      tooltip: {
        trigger: "item",
        backgroundColor: "rgba(11,17,29,0.96)",
        borderColor: "rgba(148,163,184,0.25)",
        textStyle: { color: "#F1F5F9", fontSize: 12 },
        formatter: (p: { value: [number, number, number] }) =>
          Array.isArray(p.value) && p.value.length >= 3
            ? `Predicted: ${p.value[0]}%<br/>Observed: ${p.value[1]}% (n=${p.value[2]})`
            : "",
      },
      grid: { top: 24, left: 42, right: 20, bottom: 32 },
      xAxis: {
        type: "value",
        min: 0,
        max: 100,
        name: lang === "vi" ? "Dự báo (%)" : "Predicted (%)",
        nameLocation: "middle",
        nameGap: 22,
        axisLabel: { color: "#94A3B8", fontSize: 10 },
        splitLine: { lineStyle: { color: "rgba(148,163,184,0.1)" } },
      },
      yAxis: {
        type: "value",
        min: 0,
        max: 100,
        name: lang === "vi" ? "Thực tế (%)" : "Observed (%)",
        axisLabel: { color: "#94A3B8", fontSize: 10 },
        splitLine: { lineStyle: { color: "rgba(148,163,184,0.1)" } },
      },
      series: [
        {
          name: "Ideal 45°",
          type: "line",
          symbol: "none",
          lineStyle: { type: "dashed", color: "#64748B", width: 1.5 },
          data: [
            [0, 0],
            [100, 100],
          ],
        },
        {
          name: "StatsBomb Out-of-Sample",
          type: "line",
          symbol: "circle",
          symbolSize: 8,
          lineStyle: { color: "#10B981", width: 2.5 },
          itemStyle: { color: "#10B981" },
          data: pts,
        },
      ],
    });
    const onResize = () => chartInst.current?.resize();
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, [open, report, lang]);

  useEffect(() => {
    if (!open && chartInst.current) {
      chartInst.current.dispose();
      chartInst.current = null;
    }
  }, [open]);

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/75 backdrop-blur-sm">
      <div
        id="model-calibration-modal"
        className="surface-card rounded-2xl max-w-3xl w-full p-5 sm:p-6 space-y-4 max-h-[92vh] overflow-y-auto"
      >
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 className="text-lg font-bold text-white flex items-center gap-2">
              <Award className="w-5 h-5 text-emerald-400" />
              <span>
                {lang === "vi"
                  ? "Báo Cáo Hiệu Chỉnh & Kiểm Định Tỉ Số Chính Xác (StatsBomb Open Data)"
                  : "Empirical Calibration & Exact Scoreline Validation Report"}
              </span>
            </h2>
            <p className="text-xs text-slate-400 mt-0.5">
              {report?.dataset_summary?.source} · {report?.dataset_summary?.total_matches ?? 118}{" "}
              {lang === "vi" ? "trận thực tế" : "real matches"} ·{" "}
              {(report?.dataset_summary?.total_shots_fitted ?? 2831).toLocaleString()}{" "}
              {lang === "vi" ? "cú sút" : "shots"} ·{" "}
              {(report?.dataset_summary?.total_pitch_events ?? 433871).toLocaleString()}{" "}
              {lang === "vi" ? "sự kiện sân cỏ" : "pitch events"}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg surface-subtle text-slate-400 hover:text-white"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {!report ? (
          <div className="py-10 text-center text-xs text-slate-400">
            Loading StatsBomb calibration report...
          </div>
        ) : (
          <div className="space-y-4 text-xs">
            {/* Key Out-of-Sample Scoreline & Probability Accuracy Metrics */}
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5 font-mono tabular-nums">
              <div className="rounded-xl p-3 bg-emerald-500/12 border border-emerald-500/35">
                <div className="text-[11px] font-sans text-emerald-200">
                  {lang === "vi" ? "Đúng Tỉ Số In-Play (Top-1 / Top-3)" : "In-Play Exact Score (Top-1 / Top-3)"}
                </div>
                <div className="text-base font-extrabold text-white mt-1">
                  {report.exact_score_top1_inplay_pct.toFixed(1)}% /{" "}
                  <span className="text-emerald-400">{report.exact_score_top3_inplay_pct.toFixed(1)}%</span>
                </div>
                <div className="text-[10px] text-slate-400 mt-0.5">
                  Goal MAE: {report.goal_mae_inplay.toFixed(2)}
                </div>
              </div>

              <div className="rounded-xl p-3 surface-subtle">
                <div className="text-[11px] font-sans text-slate-300">
                  {lang === "vi" ? "Đúng Tỉ Số Đầu Trận (Top-1 / Top-3)" : "Pre-Match Exact Score (Top-1 / 3)"}
                </div>
                <div className="text-base font-extrabold text-white mt-1">
                  {report.exact_score_top1_prematch_pct.toFixed(1)}% /{" "}
                  <span className="text-sky-300">{report.exact_score_top3_prematch_pct.toFixed(1)}%</span>
                </div>
                <div className="text-[10px] text-slate-400 mt-0.5">
                  Goal MAE: {report.goal_mae_prematch.toFixed(2)}
                </div>
              </div>

              <div className="rounded-xl p-3 surface-subtle">
                <div className="text-[11px] font-sans text-slate-300">
                  {lang === "vi" ? "Brier / Log-Loss 3 Cửa" : "1X2 Brier / Log-Loss"}
                </div>
                <div className="text-base font-extrabold text-amber-300 mt-1">
                  {report.multiclass_brier.toFixed(3)} · {report.multiclass_log_loss.toFixed(3)}
                </div>
                <div className="text-[10px] text-slate-400 mt-0.5">
                  ρ = {report.dixon_coles_rho.toFixed(3)} · κ = {report.bayesian_prior_kappa}
                </div>
              </div>

              <div className="rounded-xl p-3 surface-subtle">
                <div className="text-[11px] font-sans text-slate-300">
                  {lang === "vi" ? "Mô Hình Shot xG Hình Học" : "Geometric Shot xG Model"}
                </div>
                <div className="text-base font-extrabold text-emerald-300 mt-1">
                  AUC {report.shot_xg_roc_auc.toFixed(3)}
                </div>
                <div className="text-[10px] text-slate-400 mt-0.5">
                  Brier: {report.shot_xg_brier.toFixed(4)}
                </div>
              </div>
            </div>

            {/* Reliability Curve + Checkpoint Table */}
            <div className="grid grid-cols-1 md:grid-cols-12 gap-4 items-start">
              <div className="md:col-span-6 rounded-xl p-3.5 surface-subtle space-y-2">
                <div className="font-bold text-white flex items-center gap-1.5">
                  <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400" />
                  <span>
                    {lang === "vi"
                      ? "Đường Cong Độ Tin Cậy Out-of-Sample (Euro 2024)"
                      : "Out-of-Sample Reliability Diagram (Euro 2024)"}
                  </span>
                </div>
                <div ref={chartRef} className="w-full h-52" />
              </div>

              <div className="md:col-span-6 rounded-xl p-3.5 surface-subtle space-y-2">
                <div className="font-bold text-white flex items-center gap-1.5">
                  <Database className="w-3.5 h-3.5 text-sky-400" />
                  <span>
                    {lang === "vi"
                      ? "Độ Chính Xác Dự Báo Tỉ Số Theo Phút Trận Đấu"
                      : "Exact Scoreline Accuracy by Match Minute"}
                  </span>
                </div>
                <table className="w-full text-left font-mono text-[11px] tabular-nums">
                  <thead>
                    <tr className="text-slate-400 border-b border-slate-800">
                      <th className="py-1.5">{lang === "vi" ? "Phút" : "Min"}</th>
                      <th className="py-1.5">Top-1</th>
                      <th className="py-1.5">Top-3</th>
                      <th className="py-1.5">Goal MAE</th>
                      <th className="py-1.5 text-right">Brier</th>
                    </tr>
                  </thead>
                  <tbody>
                    {report.checkpoint_accuracy.map((ck) => (
                      <tr key={ck.minute} className="border-b border-slate-900/80 text-slate-200">
                        <td className="py-1.5 font-bold text-white">{ck.minute}&apos;</td>
                        <td className="py-1.5 text-emerald-400 font-semibold">
                          {ck.top1_exact_pct.toFixed(1)}%
                        </td>
                        <td className="py-1.5 text-sky-300">{ck.top3_exact_pct.toFixed(1)}%</td>
                        <td className="py-1.5">{ck.goal_mae.toFixed(2)}</td>
                        <td className="py-1.5 text-right text-slate-400">{ck.brier.toFixed(3)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
