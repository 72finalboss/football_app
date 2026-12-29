"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { ArrowLeft, CheckCircle2, CircleAlert, RotateCcw } from "lucide-react";
import { fetchProspectiveScorecard } from "@/lib/apiClient";
import { priorSourceLabel } from "@/lib/priorProvenance";
import { useMatchStore } from "@/store/useMatchStore";
import type { Language, ProspectiveInplayMetrics, ProspectiveMetrics, ProspectiveScorecardResponse } from "@/types/match";

type LoadState =
  | { kind: "loading" }
  | { kind: "error"; message: string }
  | { kind: "ready"; card: ProspectiveScorecardResponse };

function fmt(v: number | null | undefined, digits = 4): string {
  return v === null || v === undefined ? "–" : v.toFixed(digits);
}

function signed(v: number, digits = 4): string {
  return `${v > 0 ? "+" : v < 0 ? "−" : "±"}${Math.abs(v).toFixed(digits)}`;
}

function formatUtc(iso: string | null | undefined, lang: Language, withTime = true): string {
  if (!iso) return "–";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(lang === "vi" ? "vi-VN" : "en-GB", {
    year: "numeric",
    month: "short",
    day: "numeric",
    ...(withTime ? { hour: "2-digit", minute: "2-digit" } : {}),
  });
}

/** A lower-is-better score against the league-average baseline: the delta says which way, in words too. */
function ScoreTile({
  label,
  value,
  baseline,
  lang,
}: {
  label: string;
  value: number | null;
  baseline?: number | null;
  lang: Language;
}) {
  const delta = value !== null && baseline !== null && baseline !== undefined ? value - baseline : null;
  const better = delta !== null && delta < 0;
  const verdict = delta === null || delta === 0 ? ["ngang", "equal"] : better ? ["tốt hơn", "better"] : ["kém hơn", "worse"];
  return (
    <div className="surface-card rounded-2xl p-5 space-y-2">
      <div className="text-xs text-[#9CA3AF]">{label}</div>
      <div className="text-2xl font-semibold tracking-tight text-[#F5F6F8] font-mono tabular-nums">
        {fmt(value)}
      </div>
      {delta !== null && (
        <div className="flex items-start gap-1.5 text-[11px] text-[#9CA3AF]">
          <span
            className={`mt-1.5 w-1.5 h-1.5 shrink-0 rounded-full ${
              better ? "bg-emerald-400" : delta === 0 ? "bg-white/30" : "bg-amber-400"
            }`}
          />
          <span>
            <span className="font-mono tabular-nums text-[#E5E7EB]">{signed(delta)}</span>{" "}
            {lang === "vi" ? `so với trung bình giải (${verdict[0]})` : `vs league average (${verdict[1]})`}
          </span>
        </div>
      )}
    </div>
  );
}

function SourceRow({ source, m, lang }: { source: string; m: ProspectiveMetrics; lang: Language }) {
  return (
    <tr className="hairline-t">
      <td className="py-2.5 pr-4 font-sans whitespace-nowrap text-[#E5E7EB]">
        {priorSourceLabel(source, lang)}
        <span className="hidden sm:inline ml-2 font-mono text-[10px] text-[#646B78]">{source}</span>
      </td>
      <td className="py-2.5 px-3 text-right">{m.n_matches}</td>
      <td className="py-2.5 px-3 text-right text-[#F5F6F8]">{fmt(m.brier)}</td>
      <td className="py-2.5 px-3 text-right">{fmt(m.baseline_brier)}</td>
      <td className="py-2.5 px-3 text-right whitespace-nowrap">
        {signed(m.brier_gain_vs_baseline)}
        {m.brier_gain_se !== null && <span className="text-[#646B78]"> ± {fmt(m.brier_gain_se)}</span>}
      </td>
      <td className="py-2.5 pl-3 text-right">{fmt(m.log_loss)}</td>
    </tr>
  );
}

function InplayRow({ label, m, strong = false }: { label: string; m: ProspectiveInplayMetrics; strong?: boolean }) {
  return (
    <tr className={`hairline-t ${strong ? "text-[#E5E7EB]" : ""}`}>
      <td className="py-2.5 pr-4 font-sans whitespace-nowrap text-[#E5E7EB]">{label}</td>
      <td className="py-2.5 px-3 text-right">{m.n_predictions}</td>
      <td className="py-2.5 px-3 text-right">{m.n_matches}</td>
      <td className="py-2.5 px-3 text-right text-[#F5F6F8]">{fmt(m.brier)}</td>
      <td className="py-2.5 px-3 text-right">{fmt(m.baseline_brier)}</td>
      <td className="py-2.5 px-3 text-right whitespace-nowrap">
        {signed(m.brier_gain_vs_baseline)}
        {m.brier_gain_se !== null && <span className="text-[#646B78]"> ± {fmt(m.brier_gain_se)}</span>}
      </td>
      <td className="py-2.5 pl-3 text-right">{fmt(m.log_loss)}</td>
    </tr>
  );
}

export default function ProspectiveScorecardPage() {
  const lang = useMatchStore((s) => s.lang);
  const vi = lang === "vi";
  const [state, setState] = useState<LoadState>({ kind: "loading" });
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    let alive = true;
    void fetchProspectiveScorecard().then((res) => {
      if (!alive) return;
      setState(
        res.data ? { kind: "ready", card: res.data } : { kind: "error", message: res.error ?? "unavailable" }
      );
    });
    return () => {
      alive = false;
    };
  }, [reloadKey]);

  const reload = () => {
    setState({ kind: "loading" });
    setReloadKey((k) => k + 1);
  };

  return (
    <main className="max-w-[1120px] w-full mx-auto px-4 sm:px-6 py-6 space-y-8">
      <div className="flex items-center justify-between gap-3 py-3 hairline-b text-xs">
        <Link
          href="/"
          id="scorecard-back-link"
          className="inline-flex items-center gap-1.5 text-[#9CA3AF] hover:text-[#F5F6F8] transition-colors"
        >
          <ArrowLeft className="w-3.5 h-3.5" />
          <span className="font-medium">{vi ? "Tất cả trận" : "Matches"}</span>
        </Link>
        <button
          type="button"
          id="scorecard-reload-btn"
          onClick={reload}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full btn-editorial-ghost text-[11px]"
        >
          <RotateCcw className="w-3.5 h-3.5" />
          <span>{vi ? "Tải lại" : "Reload"}</span>
        </button>
      </div>

      <header className="space-y-2">
        <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight text-[#F5F6F8]">
          {vi ? "Bảng điểm dự báo tiến tới" : "Prospective scorecard"}
        </h1>
        <p className="text-sm text-[#9CA3AF] max-w-3xl">
          {vi
            ? "Xác suất Thắng / Hòa / Thua trước trận được ghi lại trước giờ bóng lăn, và xác suất trong trận được ghi khi trận đang đá, rồi chấm theo kết quả 90 phút. So sánh với xác suất trung bình của giải được ghi cùng lúc. Điểm Brier, log-loss và RPS: càng thấp càng tốt."
            : "Pre-match win / draw / loss probabilities logged before kick-off, and in-play ones logged while the match was being played, scored against the 90-minute result and compared with the league-average probabilities logged alongside them. Brier, log-loss and RPS: lower is better."}
        </p>
      </header>

      {state.kind === "loading" && (
        <div className="surface-card rounded-2xl p-8 text-center text-sm text-[#9CA3AF]">
          {vi ? "Đang tải…" : "Loading…"}
        </div>
      )}

      {state.kind === "error" && (
        <div id="scorecard-unavailable" className="surface-card rounded-2xl p-6 space-y-2 text-sm">
          <div className="inline-flex items-center gap-2 text-[#F5F6F8] font-medium">
            <CircleAlert className="w-4 h-4 text-amber-400" />
            {vi ? "Không có bảng điểm" : "Scorecard unavailable"}
          </div>
          <p className="text-[#9CA3AF]">
            {vi
              ? "Bảng điểm nằm trong cơ sở dữ liệu của máy chủ; chế độ ngoại tuyến không có. Chi tiết: "
              : "The scorecard lives in the backend's database; the offline mode has none. Detail: "}
            <span className="font-mono text-[#646B78]">{state.message}</span>
          </p>
        </div>
      )}

      {state.kind === "ready" && <ScorecardBody card={state.card} lang={lang} />}
    </main>
  );
}

function ScorecardBody({ card, lang }: { card: ProspectiveScorecardResponse; lang: Language }) {
  const vi = lang === "vi";
  const sources = Object.entries(card.by_prior_source);
  const { ledger } = card;
  return (
    <>
      {card.n_matches === 0 ? (
        <div id="scorecard-empty" className="surface-card rounded-2xl p-6 text-sm text-[#9CA3AF]">
          {vi
            ? "Chưa có dự báo nào được ghi lại có kết quả. Bảng điểm sẽ có số liệu sau khi các trận đã ghi dự báo kết thúc."
            : "No logged prediction has a result yet. The scorecard fills in once matches with a logged prediction have finished."}
        </div>
      ) : (
        <section className="space-y-3">
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
            <div className="surface-card rounded-2xl p-5 space-y-2">
              <div className="text-xs text-[#9CA3AF]">{vi ? "Số trận đã chấm" : "Matches scored"}</div>
              <div className="text-2xl font-semibold tracking-tight text-[#F5F6F8] font-mono tabular-nums">
                {card.n_matches.toLocaleString(vi ? "vi-VN" : "en-GB")}
              </div>
              <div className="text-[11px] text-[#646B78]">
                {formatUtc(card.first_kickoff_utc, lang, false)} → {formatUtc(card.last_kickoff_utc, lang, false)}
              </div>
            </div>
            <ScoreTile label={vi ? "Điểm Brier" : "Brier score"} value={card.brier} baseline={card.baseline_brier} lang={lang} />
            <ScoreTile label="Log-loss" value={card.log_loss} baseline={card.baseline_log_loss} lang={lang} />
            <ScoreTile label="RPS" value={card.rps} lang={lang} />
          </div>
          {card.brier_gain_vs_baseline !== null && (
            <p className="text-xs text-[#9CA3AF] font-mono tabular-nums">
              {vi ? "Brier tốt hơn trung bình giải" : "Brier gain vs league average"}{" "}
              <span className="text-[#F5F6F8]">{signed(card.brier_gain_vs_baseline)}</span>
              {card.brier_gain_se !== null && (
                <>
                  {" "}± {fmt(card.brier_gain_se)} ({vi ? "sai số chuẩn" : "standard error"})
                </>
              )}
            </p>
          )}
        </section>
      )}

      {sources.length > 0 && (
        <section className="space-y-3">
          <h2 className="text-sm font-medium text-[#F5F6F8]">
            {vi ? "Theo nguồn tiền trận" : "By pre-match prior source"}
          </h2>
          <div className="surface-card rounded-2xl p-5 overflow-x-auto">
            <table id="scorecard-by-source" className="w-full text-xs font-mono tabular-nums text-[#9CA3AF]">
              <thead>
                <tr className="text-[11px] font-sans text-[#646B78]">
                  <th className="pb-2 pr-4 text-left font-normal">{vi ? "Nguồn" : "Source"}</th>
                  <th className="pb-2 px-3 text-right font-normal">{vi ? "Trận" : "Matches"}</th>
                  <th className="pb-2 px-3 text-right font-normal">Brier</th>
                  <th className="pb-2 px-3 text-right font-normal whitespace-nowrap">{vi ? "Brier TB giải" : "League-avg Brier"}</th>
                  <th className="pb-2 px-3 text-right font-normal whitespace-nowrap">{vi ? "Cải thiện ± SE" : "Gain ± SE"}</th>
                  <th className="pb-2 pl-3 text-right font-normal">Log-loss</th>
                </tr>
              </thead>
              <tbody>
                {sources.map(([source, m]) => (
                  <SourceRow key={source} source={source} m={m} lang={lang} />
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <section className="space-y-3">
        <h2 className="text-sm font-medium text-[#F5F6F8]">{vi ? "Trong trận (trận đang đá)" : "In play (live matches)"}</h2>
        <p className="text-xs text-[#9CA3AF] max-w-3xl">
          {vi
            ? "Tỉ lệ 1X2 ứng dụng hiển thị khi trận đang đá, ghi lại trước khi có kết quả (tối đa một lần mỗi 5 phút, và một lần trong bù giờ hiệp hai) và chấm theo kết quả sau 90'. Đây là phép thử trong trận sạch: bộ holdout 138 trận của bước hiệu chỉnh đã được dùng lại để so sánh các phiên bản. Mốc so sánh: cùng tỉ số, thẻ đỏ và thời gian với tỉ lệ bàn thắng trung bình giải."
            : "The 1X2 the app showed while matches were being played, logged before the result existed (at most once per 5 minutes, and once in second-half stoppage time) and scored against the 90' result. This is the clean in-play test: the fit's 138-match holdout has been reused to compare versions. Baseline: the same score, red cards and clock with league-average scoring rates."}
        </p>
        {card.inplay ? (
          <div className="surface-card rounded-2xl p-5 overflow-x-auto">
            <table id="scorecard-inplay" className="w-full text-xs font-mono tabular-nums text-[#9CA3AF]">
              <thead>
                <tr className="text-[11px] font-sans text-[#646B78]">
                  <th className="pb-2 pr-4 text-left font-normal">{vi ? "Phút" : "Minute"}</th>
                  <th className="pb-2 px-3 text-right font-normal">{vi ? "Dự báo" : "Predictions"}</th>
                  <th className="pb-2 px-3 text-right font-normal">{vi ? "Trận" : "Matches"}</th>
                  <th className="pb-2 px-3 text-right font-normal">Brier</th>
                  <th className="pb-2 px-3 text-right font-normal whitespace-nowrap">{vi ? "Brier mốc" : "Baseline Brier"}</th>
                  <th className="pb-2 px-3 text-right font-normal whitespace-nowrap">{vi ? "Cải thiện ± SE" : "Gain ± SE"}</th>
                  <th className="pb-2 pl-3 text-right font-normal">Log-loss</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(card.inplay.by_minute).map(([bucket, m]) => (
                  <InplayRow key={bucket} label={`${bucket}'`} m={m} />
                ))}
                <InplayRow label={vi ? "Tất cả" : "All"} m={card.inplay} strong />
              </tbody>
            </table>
          </div>
        ) : (
          <div id="scorecard-inplay-empty" className="surface-card rounded-2xl p-6 text-sm text-[#9CA3AF]">
            {vi
              ? "Chưa có dự báo trong trận nào có kết quả. Dự báo được ghi khi ESPN báo một trận đang diễn ra."
              : "No in-play prediction has a result yet. Predictions are logged while ESPN reports a match in play."}
          </div>
        )}
      </section>

      <section className="space-y-3">
        <h2 className="text-sm font-medium text-[#F5F6F8]">{vi ? "Sổ ghi dự báo" : "Prediction ledger"}</h2>
        <div className="surface-card rounded-2xl p-5 grid grid-cols-1 sm:grid-cols-2 gap-x-8 gap-y-2.5 text-xs">
          <div className="flex items-center justify-between gap-3">
            <span className="text-[#9CA3AF]">{vi ? "Cơ sở dữ liệu" : "Database"}</span>
            <span className="inline-flex items-center gap-1.5 text-[#E5E7EB]">
              {ledger.database_connected ? (
                <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400" />
              ) : (
                <CircleAlert className="w-3.5 h-3.5 text-amber-400" />
              )}
              {ledger.database_connected ? (vi ? "đã kết nối" : "connected") : vi ? "chưa kết nối" : "not connected"}
            </span>
          </div>
          <div className="flex items-center justify-between gap-3">
            <span className="text-[#9CA3AF]">{vi ? "Lần quét gần nhất" : "Last sweep"}</span>
            <span className="font-mono tabular-nums text-[#E5E7EB]">{formatUtc(ledger.last_sweep_utc, lang)}</span>
          </div>
          <div className="flex items-center justify-between gap-3">
            <span className="text-[#9CA3AF]">{vi ? "Dự báo đã ghi" : "Predictions logged"}</span>
            <span className="font-mono tabular-nums text-[#E5E7EB]">{ledger.prediction_rows}</span>
          </div>
          <div className="flex items-center justify-between gap-3">
            <span className="text-[#9CA3AF]">{vi ? "Dự báo trong trận đã ghi" : "In-play predictions logged"}</span>
            <span className="font-mono tabular-nums text-[#E5E7EB]">
              {ledger.inplay_rows}
              {ledger.inplay_matches ? (
                <span className="text-[#646B78]">
                  {" "}
                  · {ledger.inplay_matches} {vi ? "trận" : ledger.inplay_matches === 1 ? "match" : "matches"}
                </span>
              ) : null}
            </span>
          </div>
          <div className="flex items-center justify-between gap-3">
            <span className="text-[#9CA3AF]">{vi ? "Kết quả đã ghi" : "Results logged"}</span>
            <span className="font-mono tabular-nums text-[#E5E7EB]">{ledger.result_rows}</span>
          </div>
          {Object.keys(ledger.last_sweep_counts).length > 0 && (
            <div className="sm:col-span-2 flex flex-wrap items-center gap-x-4 gap-y-1 pt-1 font-mono text-[11px] text-[#646B78]">
              {Object.entries(ledger.last_sweep_counts).map(([k, v]) => (
                <span key={k}>
                  {k.replaceAll("_", " ")} <span className="text-[#9CA3AF]">{v}</span>
                </span>
              ))}
            </div>
          )}
          {ledger.inplay_rows > 0 && Object.keys(ledger.inplay_rows_by_bucket ?? {}).length > 0 && (
            <div id="scorecard-inplay-coverage" className="sm:col-span-2 space-y-1.5 pt-1">
              <div className="text-[11px] text-[#646B78]">
                {vi
                  ? "Dự báo trong trận theo mốc 5 phút (mỗi trận đang theo dõi được ghi một lần mỗi mốc)"
                  : "In-play predictions per 5-minute bucket (each followed match is logged once per bucket)"}
              </div>
              <div className="flex items-end gap-1 h-12">
                {Object.entries(ledger.inplay_rows_by_bucket ?? {}).map(([bucket, n]) => {
                  const most = Math.max(1, ...Object.values(ledger.inplay_rows_by_bucket ?? {}));
                  return (
                    <div
                      key={bucket}
                      title={`${bucket}': ${n}`}
                      className={`flex-1 rounded-sm ${n > 0 ? "bg-sky-400/60" : "bg-amber-400/40"}`}
                      style={{ height: `${Math.max(8, (n / most) * 100)}%` }}
                    />
                  );
                })}
              </div>
              <div className="flex justify-between font-mono text-[10px] text-[#646B78]">
                <span>0&apos;</span>
                <span>45&apos;</span>
                <span>90+&apos;</span>
              </div>
            </div>
          )}
          {card.model_versions.length > 0 && (
            <div className="sm:col-span-2 text-[11px] text-[#646B78]">
              {vi ? "Phiên bản mô hình" : "Model versions"}:{" "}
              <span className="font-mono text-[#9CA3AF]">{card.model_versions.join(", ")}</span>
            </div>
          )}
        </div>
      </section>
    </>
  );
}
