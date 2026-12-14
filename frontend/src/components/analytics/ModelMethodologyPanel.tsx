"use client";

import React, { useEffect, useRef, useState } from "react";
import * as echarts from "echarts";
import { motion } from "framer-motion";
import { AnimatedNumber, SPRING_SNAPPY } from "@/components/motion/MotionPrimitives";
import { fetchModelCalibration } from "@/lib/apiClient";
import { CALIBRATED } from "@/lib/offline/engine";
import { formatCount, formatMetric } from "@/lib/probabilityFormatters";
import { useMatchStore } from "@/store/useMatchStore";
import type { ModelCalibrationReport } from "@/types/match";

// before the report loads: the same fit's shares, from the synced copy of calibrated_params.json
const FALLBACK_TIME_SHARES = CALIBRATED.time_intensity_15min_shares.map((s) => Number((s * 100).toFixed(2)));
const BAND_WINDOWS = ["0–15'", "15–30'", "30–45'", "45–60'", "60–75'", "75–90'+"];

/** Animated metric from the fitted report, or "—" while it hasn't loaded. */
function MetricNumber({ value, decimals, suffix }: { value: number | null | undefined; decimals: number; suffix?: string }) {
  return value === null || value === undefined ? <>—</> : <AnimatedNumber value={value} decimals={decimals} suffix={suffix} />;
}

export function ModelMethodologyPanel() {
  const lang = useMatchStore((s) => s.lang);
  const [report, setReport] = useState<ModelCalibrationReport | null>(null);
  const chartRef = useRef<HTMLDivElement | null>(null);
  const chartInst = useRef<echarts.ECharts | null>(null);

  useEffect(() => {
    let active = true;
    void fetchModelCalibration()
      .then((res) => {
        if (active) setReport(res);
      })
      .catch((err: unknown) => console.warn("Model calibration report failed to load.", err));
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!report || !chartRef.current) return;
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
          lineStyle: { type: "dashed", color: "rgba(255,255,255,0.22)", width: 1 },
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
    const onResize = () => chartInst.current?.resize();
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, [report, lang]);

  useEffect(() => {
    return () => {
      chartInst.current?.dispose();
      chartInst.current = null;
    };
  }, []);

  const vi = lang === "vi";
  // every figure comes from the fitted report; "—" until it has loaded (no stand-in numbers)
  const totalMatches = formatCount(report?.dataset_summary?.total_matches);
  const trainMatches = formatCount(report?.dataset_summary?.train_matches);
  const testMatches = formatCount(report?.dataset_summary?.test_matches);
  const totalShots = formatCount(report?.dataset_summary?.total_shots_fitted);
  const totalEvents = formatCount(report?.dataset_summary?.total_pitch_events);
  const rhoVal = formatMetric(report?.dixon_coles_rho, 4);
  const kappaVal = formatMetric(report?.bayesian_prior_kappa, 2);
  const lateSharePct = (
    report?.time_intensity_15min_shares?.length === 6
      ? report.time_intensity_15min_shares[5] * 100
      : FALLBACK_TIME_SHARES[5]
  ).toFixed(1);
  const timeShareBars = BAND_WINDOWS.map((window, i) => ({
    window,
    share:
      report?.time_intensity_15min_shares?.length === 6
        ? Number((report.time_intensity_15min_shares[i] * 100).toFixed(2))
        : FALLBACK_TIME_SHARES[i],
  }));

  const steps = [
    {
      num: "01",
      title: vi ? "Cường độ ghi bàn nền & Cập nhật Bayesian" : "Pre-Match Priors & Live Empirical-Bayes Updating",
      plain: vi
        ? "Trước giờ bóng lăn, mô hình ước lượng số bàn thắng trung bình mỗi đội từ phong độ mùa giải (số trận, bàn thắng, bàn thua). Khi trận đấu diễn ra, mỗi cú sút, cơ hội rõ rệt và sức ép 1/3 sân cuối sẽ tự động điều chỉnh nhịp ghi bàn theo trọng số Bayesian."
        : "Before kickoff, team scoring rates are anchored to season attacking & defensive strength via Empirical-Bayes shrinkage. Once the match starts, live shot quality, big chances, and final-third dominance smoothly update each team's live scoring pace.",
      formula: `λ_k^post(t) = (κ · λ_k^0 + E_k(t)) / (κ + w(t))   ·   κ = ${kappaVal}`,
    },
    {
      num: "02",
      title: vi ? "Hàm cường độ theo thời gian, Thẻ đỏ Markov & Trạng thái tỉ số" : "Time-Inhomogeneous Intensity, Red-Card Markov & Game State",
      plain: vi
        ? `Bàn thắng không phân bố đều suốt 90 phút — 15 phút cuối và bù giờ chiếm ${lateSharePct}% tổng số bàn trên ${totalMatches} trận StatsBomb. Ngoài ra, thẻ đỏ làm giảm sức tấn công của đội thiếu người và tăng tốc độ ghi bàn của đối thủ, còn đội đang dẫn bàn có xu hướng chơi thận trọng hơn.`
        : `Goals are not uniform across 90 minutes — the final 15 minutes + stoppage time account for ${lateSharePct}% of all goals across ${totalMatches} StatsBomb matches. Red cards shift attack/defense multipliers via a Markov transition model, while leading/trailing teams adapt tactical tempo.`,
      formula: "Λ_k(t) = λ_k^post · γ_k^red(r_H, r_A) · ψ_k^score(g_H − g_A) · ∫_t^T φ(τ) dτ",
    },
    {
      num: "03",
      title: vi ? "Phân phối tỉ số chính xác Dixon-Coles (Bivariate)" : "Dixon-Coles Bivariate Exact Scoreline Convolution",
      plain: vi
        ? `Thay vì giả định số bàn thắng còn lại của hai đội hoàn toàn độc lập, hệ số hiệu chỉnh Dixon-Coles (ρ = ${rhoVal}) hiệu chỉnh mối tương quan ở các tỉ số thấp (0–0, 1–0, 0–1, 1–1), sau đó cộng vào tỉ số hiện tại để tạo lưới xác suất 11×11 và 0–5+.`
        : `Rather than treating remaining goals as strictly independent, the Dixon-Coles low-score correlation parameter (ρ = ${rhoVal}, fitted on ${trainMatches} training matches) adjusts 0–0, 1–0, 0–1, and 1–1 outcomes before convolving with the live score to produce the full 11×11 and 0–5+ distributions.`,
      formula: "P(g_H + d_H, g_A + d_A) = τ_ρ(d_H, d_A; Λ_H, Λ_A) · Pois(d_H | Λ_H) · Pois(d_A | Λ_A)",
    },
    {
      num: "04",
      title: vi ? "xG Hình học, Thay người Thực tế & Luân lưu 5 Lượt Markov" : "Geometric Shot xG, Real Fatigue Swaps & 5-Taker Markov Shootout",
      plain: vi
        ? `Mỗi cú sút trên sân được tính xG bằng hồi quy Logistic (${totalShots} cú sút StatsBomb) theo khoảng cách (m), góc mở (°), đánh đầu và áp lực hậu vệ. Thay người mô phỏng cầu thủ thực tế theo chỉ số /90 phút và suy giảm thể lực; luân lưu giải quy hoạch động chính xác 5 lượt sút + thủ môn + đột tử.`
        : `Every shot's goal probability is computed via a calibrated logistic regression (${totalShots} StatsBomb shots) on distance (m), open goal angle (°), headers, and defender pressure. Substitutions model real starter-vs-bench per-90 rates with fatigue decay, and penalty shootouts solve exact 5-kick DP plus infinite sudden-death Markov chains.`,
      formula: `xG(d, θ) = σ(β_0 + β_d · d + β_θ · θ + β_ctx)   ·   ROC-AUC ${formatMetric(report?.shot_xg_roc_auc, 3)} · PR-AUC ${formatMetric(report?.shot_xg_pr_auc, 3)}`,
    },
  ];

  return (
    <div id="model-methodology-panel" className="space-y-7">
      {/* 1. Overall holdout accuracy summary */}
      <section className="surface-card rounded-2xl p-5 sm:p-6 space-y-6">
        <div>
          <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-[#646B78]">
            Holdout check · Train: {trainMatches} (Big-5 15/16 + WC18/22 + Euro20 + Leverkusen 23/24 + Arsenal 03/04) → Holdout: {testMatches} (Euro/Copa 2024 + AFCON 2023 + UCL Finals), reused since v3
          </p>
          <h2 className="text-base sm:text-lg font-semibold tracking-tight text-[#F5F6F8] mt-0.5">
            {vi
              ? "Độ chính xác dự báo tổng thể của mô hình"
              : "Overall Model Prediction Accuracy"}
          </h2>
          <p className="text-xs text-[#9CA3AF] mt-1 leading-relaxed max-w-2xl">
            {vi
              ? `Mọi tham số đều được huấn luyện trên ${totalMatches} trận đấu thực tế Hudl/StatsBomb Open Data (${totalShots} cú sút · ${totalEvents} sự kiện sân cỏ). Các chỉ số dưới đây đo trên ${testMatches} trận holdout đã được dùng để so sánh các phiên bản từ v3, nên chỉ mang tính tham khảo; phép thử sạch là bảng điểm dự báo trước trận (Scorecard).`
              : `All parameters are fitted across ${totalMatches} real Hudl/StatsBomb Open Data matches (${totalShots} shots · ${totalEvents} pitch events). The metrics below come from ${testMatches} held-out matches that have been used to compare versions since v3, so they are indicative only; the clean test is the prospective Scorecard.`}
          </p>
        </div>

        {/* Multi-Metric Accuracy Bar */}
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-4 py-4 hairline-t hairline-b font-mono tabular-nums">
          <div>
            <div className="text-[10px] font-sans uppercase tracking-wider text-[#646B78]">
              {vi ? "Đúng tỉ số In-Play" : "In-Play Exact (1 / 3)"}
            </div>
            <div className="text-lg font-light text-[#F5F6F8] mt-1">
              <MetricNumber value={report?.exact_score_top1_inplay_pct} decimals={1} suffix="%" />
              <span className="text-[#4B5260] mx-1">/</span>
              <span className="text-emerald-400">
                <MetricNumber value={report?.exact_score_top3_inplay_pct} decimals={1} suffix="%" />
              </span>
            </div>
            <div className="text-[10px] text-[#646B78] mt-0.5">
              MAE {formatMetric(report?.goal_mae_inplay, 2)}
            </div>
          </div>

          <div>
            <div className="text-[10px] font-sans uppercase tracking-wider text-[#646B78]">
              {vi ? "Trước trận (Top 1/3)" : "Pre-Match (1 / 3)"}
            </div>
            <div className="text-lg font-light text-[#F5F6F8] mt-1">
              <MetricNumber value={report?.exact_score_top1_prematch_pct} decimals={1} suffix="%" />
              <span className="text-[#4B5260] mx-1">/</span>
              <span className="text-[#D1D5DB]">
                <MetricNumber value={report?.exact_score_top3_prematch_pct} decimals={1} suffix="%" />
              </span>
            </div>
            <div className="text-[10px] text-[#646B78] mt-0.5">
              MAE {formatMetric(report?.goal_mae_prematch, 2)}
            </div>
          </div>

          <div>
            <div className="text-[10px] font-sans uppercase tracking-wider text-[#646B78]">
              1X2 Macro ROC-AUC
            </div>
            <div className="text-lg font-light text-emerald-400 mt-1">
              {formatMetric(report?.macro_roc_auc_overall, 3)}
            </div>
            <div className="text-[10px] text-[#646B78] mt-0.5">
              In-Play {formatMetric(report?.macro_roc_auc_inplay, 3)}
            </div>
          </div>

          <div>
            <div className="text-[10px] font-sans uppercase tracking-wider text-[#646B78]">
              1X2 Macro F1
            </div>
            <div className="text-lg font-light text-[#F5F6F8] mt-1">
              {formatMetric(report?.macro_f1_overall, 3)}
            </div>
            <div className="text-[10px] text-[#646B78] mt-0.5">
              In-Play {formatMetric(report?.macro_f1_inplay, 3)}
            </div>
          </div>

          <div>
            <div className="text-[10px] font-sans uppercase tracking-wider text-[#646B78]">
              RPS · Brier · ECE
            </div>
            <div className="text-lg font-light text-amber-400 mt-1">
              {formatMetric(report?.rps_overall, 3)}
              <span className="text-[#646B78] text-xs ml-1">· {formatMetric(report?.multiclass_brier, 3)}</span>
            </div>
            <div className="text-[10px] text-[#646B78] mt-0.5">
              ECE {formatMetric(report?.calibration_ece, 2, 100, "%")}
            </div>
          </div>

          <div>
            <div className="text-[10px] font-sans uppercase tracking-wider text-[#646B78]">
              Shot xG ROC / PR
            </div>
            <div className="text-lg font-light text-emerald-400 mt-1">
              {formatMetric(report?.shot_xg_roc_auc, 3)}
              <span className="text-[#4B5260] mx-1">/</span>
              <span className="text-[#D1D5DB]">{formatMetric(report?.shot_xg_pr_auc, 3)}</span>
            </div>
            <div className="text-[10px] text-[#646B78] mt-0.5">
              F1-Max {formatMetric(report?.shot_xg_f1_max, 3)}
            </div>
          </div>
        </div>

        {/* Reliability Curve + Minute Checkpoint Table */}
        <div className="grid grid-cols-1 md:grid-cols-12 gap-6 items-start">
          <div className="md:col-span-6 space-y-2">
            <div className="text-xs font-medium text-[#D1D5DB]">
              {vi
                ? `Đường cong độ tin cậy (Dự báo vs Thực tế — ${testMatches} trận holdout, dùng lại từ v3)`
                : `Reliability Diagram (${testMatches} holdout matches, reused since v3)`}
            </div>
            <div ref={chartRef} className="w-full h-56" />
          </div>

          <div className="md:col-span-6 space-y-2">
            <div className="text-xs font-medium text-[#D1D5DB]">
              {vi
                ? "Độ chính xác tỉ số chính xác theo phút trận đấu"
                : "Exact Scoreline Accuracy by Match Minute"}
            </div>
            <table className="w-full text-left font-mono text-[11px] tabular-nums">
              <thead>
                <tr className="text-[#646B78] hairline-b">
                  <th className="py-2 font-normal">{vi ? "Phút" : "Min"}</th>
                  <th className="py-2 font-normal">Top-1</th>
                  <th className="py-2 font-normal">Top-3</th>
                  <th className="py-2 font-normal">Goal MAE</th>
                  <th className="py-2 font-normal text-right">Brier</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/[0.05]">
                {(report?.checkpoint_accuracy ?? []).map((ck) => (
                  <tr key={ck.minute} className="text-[#D1D5DB]">
                    <td className="py-2 text-[#F5F6F8] font-medium">{ck.minute}&apos;</td>
                    <td className="py-2 text-emerald-400">{ck.top1_exact_pct.toFixed(1)}%</td>
                    <td className="py-2 text-[#F5F6F8]">{ck.top3_exact_pct.toFixed(1)}%</td>
                    <td className="py-2">{ck.goal_mae.toFixed(2)}</td>
                    <td className="py-2 text-right text-[#646B78]">{ck.brier.toFixed(3)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </section>

      {/* 2. Mathematics, Formulas & Prediction Logic */}
      <section className="surface-card rounded-2xl p-5 sm:p-6 space-y-5">
        <div>
          <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-[#646B78]">
            Mathematical Architecture &amp; Logic Pipeline
          </p>
          <h2 className="text-base sm:text-lg font-semibold tracking-tight text-[#F5F6F8] mt-0.5">
            {vi
              ? "Toán học, công thức & logic đằng sau mọi dự báo"
              : "Mathematics, Formulas & Logic Behind Every Forecast"}
          </h2>
        </div>

        <div className="divide-y divide-white/[0.06]">
          {steps.map((st) => (
            <div key={st.num} className="py-4 space-y-2.5">
              <div className="flex items-baseline gap-3">
                <span className="font-mono text-xs text-emerald-400">{st.num}</span>
                <h3 className="text-sm font-semibold text-[#F5F6F8]">{st.title}</h3>
              </div>
              <p className="text-xs text-[#9CA3AF] leading-relaxed pl-7">{st.plain}</p>
              <div className="pl-7">
                <code className="inline-block px-3 py-1.5 rounded-lg bg-white/[0.03] border border-white/[0.07] font-mono text-[11px] text-[#E5E7EB]">
                  {st.formula}
                </code>
              </div>
            </div>
          ))}
        </div>

        {/* 15-Minute Empirical Goal Intensity Distribution */}
        <div className="pt-4 hairline-t space-y-3">
          <div className="flex items-center justify-between text-xs">
            <span className="font-medium text-[#D1D5DB]">
              {vi
                ? "Phân bố xác suất ghi bàn theo từng khúc 15 phút — φ(t) (StatsBomb)"
                : "Empirical 15-Minute Goal Intensity Curve — φ(t) (StatsBomb Fitted)"}
            </span>
            <span className="font-mono text-[11px] text-[#646B78]">Σ = 100.0%</span>
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-6 gap-3">
            {timeShareBars.map((b) => (
              <div key={b.window} className="space-y-1.5 font-mono text-[11px]">
                <div className="flex items-center justify-between">
                  <span className="text-[#646B78]">{b.window}</span>
                  <span className={b.share > 20 ? "text-emerald-400 font-medium" : "text-[#E5E7EB]"}>
                    {b.share.toFixed(1)}%
                  </span>
                </div>
                <div className="w-full h-1.5 rounded-full bg-white/[0.06] overflow-hidden">
                  <motion.div
                    className={`h-full rounded-full ${b.share > 20 ? "bg-emerald-400" : "bg-white/40"}`}
                    initial={{ width: 0 }}
                    animate={{ width: `${(b.share / 26) * 100}%` }}
                    transition={SPRING_SNAPPY}
                  />
                </div>
              </div>
            ))}
          </div>
        </div>
      </section>
    </div>
  );
}
