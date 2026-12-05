"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import * as echarts from "echarts";
import { ArrowLeft, CheckCircle2, Trash2, TrendingUp, Wallet, XCircle } from "lucide-react";
import {
  deletePaperTrade,
  fetchPortfolio,
  settlePaperTrade,
} from "@/lib/apiClient";
import { formatPct } from "@/lib/probabilityFormatters";
import { useMatchStore } from "@/store/useMatchStore";
import type { PortfolioSummaryResponse } from "@/types/match";

export default function PortfolioPage() {
  const lang = useMatchStore((s) => s.lang);
  const setLang = useMatchStore((s) => s.setLang);

  const [portfolio, setPortfolio] = useState<PortfolioSummaryResponse | null>(null);
  const chartContainerRef = useRef<HTMLDivElement | null>(null);
  const chartInstanceRef = useRef<echarts.ECharts | null>(null);

  const loadPortfolio = async () => {
    const data = await fetchPortfolio();
    setPortfolio(data);
  };

  useEffect(() => {
    void loadPortfolio();
  }, []);

  const chartOption = useMemo<echarts.EChartsOption>(() => {
    const pts = portfolio?.bankroll_curve ?? [];
    return {
      backgroundColor: "transparent",
      grid: { top: 18, right: 16, bottom: 26, left: 52 },
      tooltip: {
        trigger: "axis",
        backgroundColor: "rgba(11, 17, 29, 0.95)",
        borderColor: "rgba(148, 163, 184, 0.22)",
        textStyle: { color: "#F1F5F9", fontSize: 12 },
      },
      xAxis: {
        type: "category",
        data: pts.map((p) => p.label),
        axisLabel: { color: "#94A3B8", fontSize: 10 },
        axisLine: { lineStyle: { color: "rgba(148,163,184,0.2)" } },
      },
      yAxis: {
        type: "value",
        scale: true,
        axisLabel: { color: "#94A3B8", fontSize: 11, formatter: "${value}" },
        splitLine: { lineStyle: { color: "rgba(148,163,184,0.08)" } },
      },
      series: [
        {
          name: "Bankroll ($)",
          type: "line",
          smooth: true,
          symbolSize: 6,
          lineStyle: { width: 2.5, color: "#10B981" },
          itemStyle: { color: "#10B981" },
          areaStyle: {
            color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
              { offset: 0, color: "rgba(16, 185, 129, 0.26)" },
              { offset: 1, color: "rgba(16, 185, 129, 0.01)" },
            ]),
          },
          data: pts.map((p) => p.bankroll),
        },
      ],
    };
  }, [portfolio]);

  useEffect(() => {
    const el = chartContainerRef.current;
    if (!el) return;
    const chart = echarts.init(el);
    chartInstanceRef.current = chart;
    const obs = new ResizeObserver(() => chart.resize());
    obs.observe(el);
    return () => {
      obs.disconnect();
      chart.dispose();
      chartInstanceRef.current = null;
    };
  }, [portfolio !== null]);

  useEffect(() => {
    if (chartInstanceRef.current && portfolio) {
      chartInstanceRef.current.setOption(chartOption, { notMerge: true });
    }
  }, [chartOption, portfolio]);

  const handleSettle = async (id: number, outcome: "won" | "lost" | "void") => {
    await settlePaperTrade(id, outcome);
    await loadPortfolio();
  };

  const handleDelete = async (id: number) => {
    await deletePaperTrade(id);
    await loadPortfolio();
  };

  return (
    <main className="max-w-6xl mx-auto px-4 sm:px-6 py-6 sm:py-8 space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-3 pb-4 border-b border-slate-800/80">
        <div className="flex items-center gap-3">
          <Link
            href="/"
            id="portfolio-back-lobby-link"
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg surface-subtle text-xs text-slate-300 hover:text-white"
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            <span>{lang === "vi" ? "Sảnh trận đấu" : "All Matches"}</span>
          </Link>
          <div>
            <h1 className="text-xl sm:text-2xl font-extrabold text-white flex items-center gap-2">
              <Wallet className="w-5 h-5 text-emerald-400" />
              <span>
                {lang === "vi"
                  ? "Danh Mục Kèo Ảo & Kiểm Định Brier Score"
                  : "Paper-Trade Portfolio & Brier Score Calibration"}
              </span>
            </h1>
            <p className="text-xs text-slate-400">
              {lang === "vi"
                ? "Theo dõi lợi nhuận giả lập (ROI %) và độ chính xác xác suất (Brier Score càng gần 0 càng chuẩn)."
                : "Track simulated Kelly bankroll ROI and probabilistic calibration (lower Brier Score = sharper forecasts)."}
            </p>
          </div>
        </div>

        <div className="inline-flex rounded-xl p-0.5 surface-subtle text-xs">
          <button
            type="button"
            onClick={() => setLang("vi")}
            className={`px-3 py-1.5 rounded-lg font-bold ${
              lang === "vi" ? "bg-emerald-500 text-slate-950" : "text-slate-400"
            }`}
          >
            VI
          </button>
          <button
            type="button"
            onClick={() => setLang("en")}
            className={`px-3 py-1.5 rounded-lg font-bold ${
              lang === "en" ? "bg-emerald-500 text-slate-950" : "text-slate-400"
            }`}
          >
            EN
          </button>
        </div>
      </header>

      {portfolio && (
        <>
          {/* KPI Summary Row */}
          <section className="grid grid-cols-2 lg:grid-cols-5 gap-3 font-mono tabular-nums">
            <div className="surface-card rounded-2xl p-4">
              <div className="text-xs font-sans text-slate-400">
                {lang === "vi" ? "Vốn Ảo Hiện Tại" : "Virtual Bankroll"}
              </div>
              <div className="text-2xl font-extrabold text-white mt-1">
                ${portfolio.current_bankroll.toFixed(2)}
              </div>
            </div>
            <div className="surface-card rounded-2xl p-4">
              <div className="text-xs font-sans text-slate-400">
                {lang === "vi" ? "Lãi / Lỗ (P&L)" : "Net P&L"}
              </div>
              <div
                className={`text-2xl font-extrabold mt-1 ${
                  portfolio.total_pnl >= 0 ? "text-emerald-400" : "text-red-400"
                }`}
              >
                {portfolio.total_pnl >= 0 ? "+" : ""}${portfolio.total_pnl.toFixed(2)}
              </div>
            </div>
            <div className="surface-card rounded-2xl p-4">
              <div className="text-xs font-sans text-slate-400">ROI % / Win Rate</div>
              <div className="text-2xl font-extrabold text-amber-300 mt-1">
                {portfolio.roi_pct >= 0 ? "+" : ""}
                {portfolio.roi_pct.toFixed(1)}%
              </div>
              <div className="text-[11px] text-slate-400 mt-0.5">
                {portfolio.won_trades}W – {portfolio.lost_trades}L ({portfolio.win_rate_pct}%)
              </div>
            </div>
            <div className="surface-card rounded-2xl p-4">
              <div className="text-xs font-sans text-slate-400">Model Brier Score</div>
              <div className="text-2xl font-extrabold text-emerald-400 mt-1">
                {portfolio.model_brier_score !== null && portfolio.model_brier_score !== undefined
                  ? portfolio.model_brier_score.toFixed(4)
                  : "—"}
              </div>
              <div className="text-[11px] font-sans text-slate-400 mt-0.5">
                {lang === "vi" ? "0.000 = Hoàn hảo" : "0.000 = Perfect"}
              </div>
            </div>
            <div className="surface-card rounded-2xl p-4">
              <div className="text-xs font-sans text-slate-400">
                {lang === "vi" ? "Lệnh Đang Mở" : "Open Positions"}
              </div>
              <div className="text-2xl font-extrabold text-sky-400 mt-1">
                {portfolio.open_trades}
              </div>
              <div className="text-[11px] font-sans text-slate-400 mt-0.5">
                {portfolio.total_trades} {lang === "vi" ? "tổng lệnh" : "total"}
              </div>
            </div>
          </section>

          {/* Cumulative Bankroll Chart */}
          <section className="surface-card rounded-2xl p-4 sm:p-5 space-y-2">
            <h2 className="text-sm font-bold text-white flex items-center gap-2">
              <TrendingUp className="w-4 h-4 text-emerald-400" />
              <span>
                {lang === "vi" ? "Đường Tăng Trưởng Vốn Ảo (Equity Curve)" : "Virtual Bankroll Equity Curve"}
              </span>
            </h2>
            <div ref={chartContainerRef} id="portfolio-equity-chart" className="w-full h-[210px]" />
          </section>

          {/* Trade Ledger */}
          <section className="surface-card rounded-2xl p-4 sm:p-5 space-y-3">
            <h2 className="text-sm font-bold text-white">
              {lang === "vi" ? "Nhật Ký Lệnh Paper-Trading" : "Paper-Trade Ledger"}
            </h2>
            {portfolio.trades.length === 0 ? (
              <div className="rounded-xl p-6 surface-subtle text-center text-xs text-slate-400">
                {lang === "vi"
                  ? "Chưa có lệnh nào — Mở một trận đấu → Tab 'Kèo & +EV Edge' và bấm 'Ghi Kèo Ảo' để bắt đầu kiểm chứng mô hình!"
                  : "No paper trades yet — Open any match → 'Markets & +EV' tab and click 'Paper Trade' to start tracking ROI & Brier Score!"}
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs border-collapse min-w-[680px]">
                  <thead>
                    <tr className="text-[11px] text-slate-400 border-b border-slate-800 text-left">
                      <th className="py-2 pr-2">{lang === "vi" ? "Trận / Cửa" : "Match / Selection"}</th>
                      <th className="py-2 px-2 text-right">Min</th>
                      <th className="py-2 px-2 text-right">Model%</th>
                      <th className="py-2 px-2 text-right">Odds</th>
                      <th className="py-2 px-2 text-right">+EV%</th>
                      <th className="py-2 px-2 text-right">Stake</th>
                      <th className="py-2 px-2 text-right">P&L</th>
                      <th className="py-2 pl-2 text-right">{lang === "vi" ? "Tất toán" : "Settle"}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/60 font-mono tabular-nums">
                    {portfolio.trades.map((tr) => (
                      <tr key={tr.id} className="hover:bg-slate-900/40">
                        <td className="py-2.5 pr-2 font-sans">
                          <div className="font-semibold text-white">{tr.selection_label}</div>
                          <div className="text-[11px] text-slate-400">{tr.match_label}</div>
                        </td>
                        <td className="py-2.5 px-2 text-right text-slate-300">
                          {Math.round(tr.entry_minute)}&apos;
                        </td>
                        <td className="py-2.5 px-2 text-right text-slate-200">
                          {formatPct(tr.model_prob)}
                        </td>
                        <td className="py-2.5 px-2 text-right text-white font-semibold">
                          {tr.taken_odds.toFixed(2)}
                        </td>
                        <td
                          className={`py-2.5 px-2 text-right font-semibold ${
                            tr.ev_at_entry_pct >= 0 ? "text-emerald-400" : "text-slate-400"
                          }`}
                        >
                          {tr.ev_at_entry_pct >= 0 ? "+" : ""}
                          {tr.ev_at_entry_pct.toFixed(1)}%
                        </td>
                        <td className="py-2.5 px-2 text-right text-slate-300">
                          ${tr.stake.toFixed(0)}
                        </td>
                        <td
                          className={`py-2.5 px-2 text-right font-bold ${
                            tr.status === "won"
                              ? "text-emerald-400"
                              : tr.status === "lost"
                              ? "text-red-400"
                              : "text-slate-400"
                          }`}
                        >
                          {tr.status === "open"
                            ? "OPEN"
                            : `${tr.pnl >= 0 ? "+" : ""}$${tr.pnl.toFixed(2)}`}
                        </td>
                        <td className="py-2.5 pl-2 text-right">
                          <div className="inline-flex items-center gap-1">
                            {tr.status === "open" && (
                              <>
                                <button
                                  type="button"
                                  id={`settle-won-${tr.id}`}
                                  onClick={() => void handleSettle(tr.id, "won")}
                                  className="px-2 py-1 rounded bg-emerald-500/20 text-emerald-300 hover:bg-emerald-500/30 font-sans text-[11px] font-semibold inline-flex items-center gap-0.5"
                                >
                                  <CheckCircle2 className="w-3 h-3" />
                                  Won
                                </button>
                                <button
                                  type="button"
                                  id={`settle-lost-${tr.id}`}
                                  onClick={() => void handleSettle(tr.id, "lost")}
                                  className="px-2 py-1 rounded bg-red-500/20 text-red-300 hover:bg-red-500/30 font-sans text-[11px] font-semibold inline-flex items-center gap-0.5"
                                >
                                  <XCircle className="w-3 h-3" />
                                  Lost
                                </button>
                              </>
                            )}
                            <button
                              type="button"
                              onClick={() => void handleDelete(tr.id)}
                              className="p-1 rounded text-slate-400 hover:text-red-400"
                              aria-label="Delete trade"
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </>
      )}
    </main>
  );
}
