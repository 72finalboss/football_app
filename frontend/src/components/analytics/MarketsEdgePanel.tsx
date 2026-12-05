"use client";

import React, { useMemo, useState } from "react";
import Link from "next/link";
import { CheckCircle2, Flame, Scale, TrendingUp, Wallet } from "lucide-react";
import { postPaperTrade } from "@/lib/apiClient";
import { t } from "@/lib/i18n";
import { formatPct } from "@/lib/probabilityFormatters";
import { useMatchStore } from "@/store/useMatchStore";
import type {
  MarketOutcomePrice,
  MatchMarketsResponse,
  MatchSummary,
} from "@/types/match";

interface MarketsEdgePanelProps {
  match: MatchSummary;
  markets: MatchMarketsResponse;
  kellyFraction: number;
  onChangeKellyFraction: (k: number) => void;
}

export function MarketsEdgePanel({
  match,
  markets,
  kellyFraction,
  onChangeKellyFraction,
}: MarketsEdgePanelProps) {
  const lang = useMatchStore((s) => s.lang);
  const copy = t(lang);

  const [bankroll, setBankroll] = useState<number>(1000);
  const [customOddsMap, setCustomOddsMap] = useState<Record<string, string>>({});
  const [placedKeys, setPlacedKeys] = useState<Record<string, boolean>>({});
  const [toastMsg, setToastMsg] = useState<string | null>(null);
  const [subTab, setSubTab] = useState<"main" | "totals" | "ah" | "timing">("main");

  const calcDynamicMetrics = (item: MarketOutcomePrice) => {
    const rawOverride = customOddsMap[item.market_key];
    const parsedOverride = rawOverride ? Number(rawOverride) : NaN;
    const odds =
      Number.isFinite(parsedOverride) && parsedOverride > 1.01
        ? parsedOverride
        : item.market_odds ?? null;

    if (!odds || item.probability <= 0.002) {
      return { odds, evPct: null as number | null, kellyPct: 0, stake: 0 };
    }
    const evPct = Number(((item.probability * odds - 1) * 100).toFixed(2));
    const b = odds - 1;
    const fullKelly = b > 0 ? Math.max(0, (b * item.probability - (1 - item.probability)) / b) : 0;
    const kellyPct = Number(Math.min(10, fullKelly * kellyFraction * 100).toFixed(2));
    const stake = Number(((bankroll * kellyPct) / 100).toFixed(1));
    return { odds, evPct, kellyPct, stake };
  };

  const handlePaperTrade = async (item: MarketOutcomePrice) => {
    const { odds, stake } = calcDynamicMetrics(item);
    const chosenOdds = odds ?? item.fair_odds ?? 2.0;
    const chosenStake = stake >= 5 ? stake : 25;
    await postPaperTrade({
      match_id: match.match_id,
      match_label: `${match.home_team} vs ${match.away_team}`,
      market_key: item.market_key,
      selection_label: lang === "vi" ? item.label_vi : item.label_en,
      entry_minute: match.current_minute,
      model_prob: item.probability,
      taken_odds: chosenOdds,
      stake: chosenStake,
    });
    setPlacedKeys((prev) => ({ ...prev, [item.market_key]: true }));
    setToastMsg(
      `${copy.tradePlacedToast} (${lang === "vi" ? item.label_vi : item.label_en} @ ${chosenOdds.toFixed(2)} · $${chosenStake})`
    );
    setTimeout(() => setToastMsg(null), 3500);
  };

  const allMarketsFlat = useMemo(
    () => [
      ...markets.main_markets,
      ...markets.totals_markets,
      ...markets.btts_and_clean_sheet,
      ...markets.next_goal_markets,
      ...markets.knockout_markets,
    ],
    [markets]
  );

  const dynamicTopEdges = useMemo(() => {
    return allMarketsFlat
      .map((item) => ({ item, dyn: calcDynamicMetrics(item) }))
      .filter(({ item, dyn }) => dyn.evPct !== null && dyn.evPct > 0.2 && item.probability >= 0.06 && item.probability <= 0.94)
      .sort((a, b) => (b.dyn.evPct ?? -99) - (a.dyn.evPct ?? -99))
      .slice(0, 4);
  }, [allMarketsFlat, customOddsMap, kellyFraction, bankroll]);

  const renderMarketRows = (items: MarketOutcomePrice[]) => (
    <div className="overflow-x-auto">
      <table className="w-full text-xs border-collapse min-w-[540px]">
        <thead>
          <tr className="text-[11px] text-slate-400 border-b border-slate-800/80 text-left">
            <th className="py-2 pr-2 font-medium">{lang === "vi" ? "Cửa kèo" : "Selection"}</th>
            <th className="py-2 px-2 font-medium text-right">{lang === "vi" ? "Xác suất" : "Model %"}</th>
            <th className="py-2 px-2 font-medium text-right">{lang === "vi" ? "Odds chuẩn" : "Fair Odds"}</th>
            <th className="py-2 px-2 font-medium text-right">{lang === "vi" ? "Odds nhà cái" : "Bookie Odds"}</th>
            <th className="py-2 px-2 font-medium text-right">+EV %</th>
            <th className="py-2 px-2 font-medium text-right">Kelly ($)</th>
            <th className="py-2 pl-2 font-medium text-right">{lang === "vi" ? "Thử nghiệm" : "Action"}</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-800/60 font-mono tabular-nums">
          {items.map((item) => {
            const dyn = calcDynamicMetrics(item);
            const isPositive = (dyn.evPct ?? -1) > 0;
            const placed = placedKeys[item.market_key];
            return (
              <tr key={item.market_key} className="hover:bg-slate-900/50 transition">
                <td className="py-2.5 pr-2 font-sans font-medium text-slate-200">
                  {lang === "vi" ? item.label_vi : item.label_en}
                </td>
                <td className="py-2.5 px-2 text-right text-white font-semibold">
                  {formatPct(item.probability)}
                </td>
                <td className="py-2.5 px-2 text-right text-slate-300">
                  {item.fair_odds ? item.fair_odds.toFixed(2) : "—"}
                </td>
                <td className="py-2.5 px-2 text-right">
                  <input
                    type="number"
                    step="0.05"
                    min="1.02"
                    aria-label={`Bookmaker odds for ${item.market_key}`}
                    value={customOddsMap[item.market_key] ?? (item.market_odds ? item.market_odds.toFixed(2) : "")}
                    onChange={(e) =>
                      setCustomOddsMap((prev) => ({ ...prev, [item.market_key]: e.target.value }))
                    }
                    className="w-16 text-right rounded-md px-1.5 py-1 bg-slate-950 border border-slate-800 text-slate-100 focus:border-emerald-500/60 focus:outline-none"
                  />
                </td>
                <td
                  className={`py-2.5 px-2 text-right font-bold ${
                    isPositive ? "text-emerald-400" : "text-slate-400"
                  }`}
                >
                  {dyn.evPct !== null ? `${dyn.evPct > 0 ? "+" : ""}${dyn.evPct.toFixed(1)}%` : "—"}
                </td>
                <td className="py-2.5 px-2 text-right text-amber-300">
                  {dyn.kellyPct > 0 ? `$${dyn.stake} (${dyn.kellyPct}%)` : "—"}
                </td>
                <td className="py-2.5 pl-2 text-right">
                  <button
                    type="button"
                    id={`paper-trade-${item.market_key}`}
                    onClick={() => void handlePaperTrade(item)}
                    className={`px-2.5 py-1 rounded-lg font-sans text-[11px] font-semibold inline-flex items-center gap-1 transition ${
                      placed
                        ? "bg-emerald-500/20 text-emerald-300 border border-emerald-500/40"
                        : isPositive
                        ? "bg-emerald-500 text-slate-950 hover:bg-emerald-400"
                        : "surface-subtle text-slate-300 hover:text-white"
                    }`}
                  >
                    {placed ? <CheckCircle2 className="w-3 h-3" /> : null}
                    <span>{copy.paperTradeBtn}</span>
                  </button>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );

  return (
    <section className="surface-card rounded-2xl p-4 sm:p-5 space-y-4">
      {/* Header + Bankroll / Kelly Fraction Controls */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-base sm:text-lg font-bold text-white flex items-center gap-2">
            <TrendingUp className="w-4 h-4 text-emerald-400" />
            <span>
              {lang === "vi"
                ? "Bảng Kèo Fair Odds, Quét +EV & Định Lượng Kelly"
                : "Live Fair Odds, +EV Edge Scanner & Kelly Terminal"}
            </span>
          </h2>
          <p className="text-xs text-slate-400 mt-0.5">
            {lang === "vi"
              ? "Tính trực tiếp từ Ma trận tỉ số 11×11 · Nhập Odds nhà cái bất kỳ để đo +EV% và ghi lệnh vào Danh mục ảo"
              : "Derived analytically from the 11×11 Score Matrix · Edit any Bookie Odds to scan +EV% and log Paper Trades"}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <label className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg surface-subtle">
            <span className="text-slate-400">Bankroll $</span>
            <input
              type="number"
              min="50"
              step="100"
              value={bankroll}
              onChange={(e) => setBankroll(Math.max(50, Number(e.target.value) || 1000))}
              className="w-16 bg-transparent font-mono font-bold text-white text-right focus:outline-none"
            />
          </label>

          <div className="inline-flex rounded-lg p-0.5 surface-subtle">
            {[
              { val: 0.25, lbl: "¼ Kelly" },
              { val: 0.5, lbl: "½ Kelly" },
              { val: 1.0, lbl: "Full" },
            ].map((k) => (
              <button
                key={k.lbl}
                type="button"
                onClick={() => onChangeKellyFraction(k.val)}
                className={`px-2 py-1 rounded-md font-semibold transition ${
                  Math.abs(kellyFraction - k.val) < 0.01
                    ? "bg-emerald-500 text-slate-950"
                    : "text-slate-400 hover:text-white"
                }`}
              >
                {k.lbl}
              </button>
            ))}
          </div>

          <Link
            href="/portfolio"
            id="markets-open-portfolio-link"
            className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-slate-800 text-slate-200 hover:text-white font-semibold"
          >
            <Wallet className="w-3.5 h-3.5 text-emerald-400" />
            <span>{copy.portfolioBtn}</span>
          </Link>
        </div>
      </div>

      {toastMsg && (
        <div
          id="paper-trade-toast"
          className="rounded-xl px-3.5 py-2.5 bg-emerald-500/15 border border-emerald-500/40 text-xs text-emerald-300 font-medium flex items-center gap-2"
        >
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{toastMsg}</span>
        </div>
      )}

      {/* Top +EV Value Edges Spotlight */}
      {dynamicTopEdges.length > 0 && (
        <div className="rounded-xl p-3 bg-emerald-500/10 border border-emerald-500/25 space-y-2">
          <div className="text-xs font-bold text-emerald-300 flex items-center gap-1.5">
            <Flame className="w-3.5 h-3.5" />
            <span>
              {lang === "vi"
                ? "Cơ hội +EV nổi bật (Chênh lệch Bayesian Live vs Thị trường)"
                : "Top Analytical +EV Edges (Bayesian Live vs Market Line)"}
            </span>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs">
            {dynamicTopEdges.map(({ item, dyn }) => (
              <div
                key={`edge-${item.market_key}`}
                className="rounded-lg p-2.5 bg-slate-950/75 border border-slate-800 flex items-center justify-between gap-2"
              >
                <div className="min-w-0">
                  <div className="font-semibold text-white truncate">
                    {lang === "vi" ? item.label_vi : item.label_en}
                  </div>
                  <div className="text-[11px] font-mono text-slate-400">
                    Fair {item.fair_odds?.toFixed(2)} vs Mkt {dyn.odds?.toFixed(2)}
                  </div>
                </div>
                <div className="text-right font-mono shrink-0">
                  <div className="font-bold text-emerald-400">
                    +{(dyn.evPct ?? 0).toFixed(1)}% EV
                  </div>
                  <div className="text-[11px] text-amber-300">
                    Kelly ${dyn.stake}
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Sub-Tabs for Clean Scannability */}
      <div className="flex flex-wrap gap-1.5 text-xs">
        {[
          { id: "main", vi: "1X2 · Cơ Hội Kép · DNB", en: "1X2 · Double Chance · DNB" },
          { id: "totals", vi: "Tài/Xỉu · BTTS · Sạch Lưới", en: "O/U Totals · BTTS · Clean Sheet" },
          { id: "ah", vi: "Kèo Chấp Châu Á (Asian Handicap)", en: "Asian Handicap (Quarter-Lines)" },
          { id: "timing", vi: "Thời Điểm Bàn Thắng & Bàn Kế Tiếp", en: "Goal Timing (5'/10'/15') & Next Goal" },
        ].map((tab) => (
          <button
            key={tab.id}
            type="button"
            id={`markets-subtab-${tab.id}`}
            onClick={() => setSubTab(tab.id as typeof subTab)}
            className={`px-3 py-1.5 rounded-lg font-semibold transition ${
              subTab === tab.id
                ? "bg-slate-800 text-white border border-slate-600"
                : "surface-subtle text-slate-400 hover:text-white"
            }`}
          >
            {lang === "vi" ? tab.vi : tab.en}
          </button>
        ))}
      </div>

      {subTab === "main" && (
        <div className="space-y-4">
          {renderMarketRows(markets.main_markets)}
          {markets.knockout_markets.length > 0 && (
            <div className="space-y-2 pt-2 border-t border-slate-800">
              <h3 className="text-xs font-bold text-amber-300 uppercase tracking-wider">
                {lang === "vi" ? "Thị Trường Đi Tiếp / Knockout" : "Knockout Qualification Markets"}
              </h3>
              {renderMarketRows(markets.knockout_markets)}
            </div>
          )}
        </div>
      )}

      {subTab === "totals" && (
        <div className="space-y-5">
          {renderMarketRows(markets.totals_markets)}
          <div className="pt-3 border-t border-slate-800">
            <h3 className="text-xs font-bold text-slate-300 mb-2">
              {lang === "vi" ? "Cả Hai Đội Ghi Bàn (BTTS) & Giữ Sạch Lưới" : "BTTS & Clean Sheets"}
            </h3>
            {renderMarketRows(markets.btts_and_clean_sheet)}
          </div>
        </div>
      )}

      {subTab === "ah" && (
        <div className="overflow-x-auto">
          <div className="text-xs text-slate-400 mb-2 flex items-center gap-1.5">
            <Scale className="w-3.5 h-3.5 text-emerald-400" />
            <span>
              {lang === "vi"
                ? "Bao gồm chuẩn xác kèo chấp đồng banh (0.0), nửa trái (-0.5) và kèo phần tư (-0.25 / -0.75) tách đôi tiền cược."
                : "Includes exact push refunds and split-stake pricing for quarter-ball lines (-0.25, -0.75, +0.25, +0.75)."}
            </span>
          </div>
          <table className="w-full text-xs border-collapse min-w-[520px] font-mono tabular-nums">
            <thead>
              <tr className="text-[11px] font-sans text-slate-400 border-b border-slate-800 text-left">
                <th className="py-2 pr-2">{match.home_short} Line</th>
                <th className="py-2 px-2 text-right">{match.home_short} Win%</th>
                <th className="py-2 px-2 text-right">Push%</th>
                <th className="py-2 px-2 text-right">{match.away_short} Win%</th>
                <th className="py-2 px-2 text-right">{match.home_short} Fair</th>
                <th className="py-2 pl-2 text-right">{match.away_short} Fair</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60">
              {markets.asian_handicaps.map((ah) => (
                <tr key={ah.line} className="hover:bg-slate-900/50">
                  <td className="py-2 pr-2 font-bold text-white">{ah.label}</td>
                  <td className="py-2 px-2 text-right text-emerald-400 font-semibold">
                    {formatPct(ah.home_win_prob)}
                  </td>
                  <td className="py-2 px-2 text-right text-slate-400">
                    {formatPct(ah.push_prob)}
                  </td>
                  <td className="py-2 px-2 text-right text-orange-400 font-semibold">
                    {formatPct(ah.away_win_prob)}
                  </td>
                  <td className="py-2 px-2 text-right text-slate-200">
                    {ah.home_fair_odds ? ah.home_fair_odds.toFixed(2) : "—"}
                  </td>
                  <td className="py-2 pl-2 text-right text-slate-200">
                    {ah.away_fair_odds ? ah.away_fair_odds.toFixed(2) : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {subTab === "timing" && (
        <div className="space-y-4">
          {/* Goal Arrival Intensity Gauges */}
          <div className="grid grid-cols-3 gap-3 text-center">
            {[
              { lbl: lang === "vi" ? "Bàn trong 5' tới" : "Goal in Next 5'", val: markets.goal_timing.next_5m },
              { lbl: lang === "vi" ? "Bàn trong 10' tới" : "Goal in Next 10'", val: markets.goal_timing.next_10m },
              { lbl: lang === "vi" ? "Bàn trong 15' tới" : "Goal in Next 15'", val: markets.goal_timing.next_15m },
            ].map((g) => (
              <div key={g.lbl} className="rounded-xl p-3 surface-subtle space-y-1">
                <div className="text-[11px] text-slate-400">{g.lbl}</div>
                <div className="text-xl font-mono font-extrabold tabular-nums text-amber-300">
                  {formatPct(g.val)}
                </div>
                <div className="w-full h-1.5 rounded-full bg-slate-900 overflow-hidden">
                  <div
                    className="h-full bg-amber-400"
                    style={{ width: `${Math.min(100, g.val * 100).toFixed(1)}%` }}
                  />
                </div>
              </div>
            ))}
          </div>

          {renderMarketRows(markets.next_goal_markets)}
        </div>
      )}
    </section>
  );
}
