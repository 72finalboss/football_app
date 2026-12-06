"use client";

import React, { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Database, Globe, Link2, RefreshCw, Search, X } from "lucide-react";
import {
  fetchStatsBombCatalog,
  importEspnMatch,
  importStatsBombMatch,
  syncExternalMatches,
} from "@/lib/apiClient";
import { useMatchStore } from "@/store/useMatchStore";
import type { StatsBombCatalogEntry } from "@/types/match";

interface RealDataImportModalProps {
  open: boolean;
  onClose: () => void;
}

const ESPN_COMP_OPTIONS: { slug: string; label: string }[] = [
  { slug: "eng.1", label: "Premier League" },
  { slug: "esp.1", label: "La Liga" },
  { slug: "ita.1", label: "Serie A" },
  { slug: "ger.1", label: "Bundesliga" },
  { slug: "fra.1", label: "Ligue 1" },
  { slug: "uefa.champions", label: "UEFA Champions League" },
  { slug: "uefa.europa", label: "UEFA Europa League" },
  { slug: "uefa.europa.conf", label: "Conference League" },
  { slug: "uefa.nations", label: "UEFA Nations League" },
  { slug: "fifa.worldq.uefa", label: "WC Qualifiers (UEFA)" },
  { slug: "fifa.worldq.conmebol", label: "WC Qualifiers (CONMEBOL)" },
  { slug: "fifa.friendly", label: "International Friendlies" },
];

const SB_SEASONS: { compId: number; seasonId: number; label: string }[] = [
  { compId: 55, seasonId: 282, label: "UEFA Euro 2024 (51 Matches)" },
  { compId: 43, seasonId: 106, label: "FIFA World Cup 2022 (64 Matches)" },
  { compId: 16, seasonId: 4, label: "Champions League 2018/19 Final" },
  { compId: 16, seasonId: 1, label: "Champions League 2017/18 Final" },
  { compId: 16, seasonId: 37, label: "Champions League 2004/05 Final" },
];

export function RealDataImportModal({ open, onClose }: RealDataImportModalProps) {
  const router = useRouter();
  const lang = useMatchStore((s) => s.lang);
  const setMatches = useMatchStore((s) => s.setMatches);
  const setFullState = useMatchStore((s) => s.setFullState);

  const [tab, setTab] = useState<"espn_url" | "multi_sync" | "statsbomb">("espn_url");
  const [espnInput, setEspnInput] = useState("");
  const [selectedSlugs, setSelectedSlugs] = useState<string[]>([
    "eng.1",
    "uefa.champions",
    "uefa.europa",
    "esp.1",
    "ita.1",
    "ger.1",
  ]);
  const [matchDate, setMatchDate] = useState("");
  const [sbSeasonIdx, setSbSeasonIdx] = useState(0);
  const [sbCatalog, setSbCatalog] = useState<StatsBombCatalogEntry[]>([]);
  const [sbSearch, setSbSearch] = useState("");
  const [busy, setBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");

  useEffect(() => {
    if (!open || tab !== "statsbomb") return;
    let active = true;
    const sel = SB_SEASONS[sbSeasonIdx] ?? SB_SEASONS[0];
    setBusy(true);
    void fetchStatsBombCatalog(sel.compId, sel.seasonId)
      .then((items) => {
        if (active) setSbCatalog(items);
      })
      .finally(() => {
        if (active) setBusy(false);
      });
    return () => {
      active = false;
    };
  }, [open, tab, sbSeasonIdx]);

  if (!open) return null;

  const toggleSlug = (slug: string) => {
    setSelectedSlugs((prev) =>
      prev.includes(slug) ? prev.filter((s) => s !== slug) : [...prev, slug]
    );
  };

  const handleImportEspn = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!espnInput.trim() || busy) return;
    setBusy(true);
    setErrorMsg("");
    try {
      const imported = await importEspnMatch(espnInput.trim());
      if (!imported) {
        setErrorMsg(
          lang === "vi"
            ? "Không tìm thấy trận đấu ESPN từ mã ID / URL này. Hãy kiểm tra lại gameId."
            : "Could not resolve an ESPN soccer match from that ID or URL."
        );
        return;
      }
      setFullState(imported);
      onClose();
      router.push(`/match/custom?id=${encodeURIComponent(imported.match.match_id)}`);
    } finally {
      setBusy(false);
    }
  };

  const handleMultiSync = async () => {
    setBusy(true);
    setErrorMsg("");
    try {
      const ymd = matchDate ? matchDate.replace(/-/g, "") : undefined;
      const list = await syncExternalMatches({
        leagues: selectedSlugs.length > 0 ? selectedSlugs : undefined,
        date: ymd,
      });
      setMatches(list);
      onClose();
    } finally {
      setBusy(false);
    }
  };

  const handleImportStatsBomb = async (entry: StatsBombCatalogEntry) => {
    setBusy(true);
    setErrorMsg("");
    try {
      const res = await importStatsBombMatch({
        statsbomb_match_id: entry.statsbomb_match_id,
        competition_id: entry.competition_id,
        season_id: entry.season_id,
        initial_minute: 65,
      });
      if (res) {
        setFullState(res);
        onClose();
        const targetHref = entry.is_bundled
          ? `/match/${res.match.match_id}`
          : `/match/custom?id=${encodeURIComponent(res.match.match_id)}`;
        router.push(targetHref);
      }
    } finally {
      setBusy(false);
    }
  };

  const filteredSb = sbCatalog.filter((c) => {
    const q = sbSearch.trim().toLowerCase();
    if (!q) return true;
    return `${c.home_team} ${c.away_team} ${c.stage} ${c.match_date}`.toLowerCase().includes(q);
  });

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/75 backdrop-blur-sm">
      <div
        id="real-data-import-modal"
        className="surface-card rounded-2xl max-w-2xl w-full p-5 sm:p-6 space-y-4 max-h-[90vh] overflow-y-auto"
      >
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 className="text-lg font-bold text-white">
              {lang === "vi"
                ? "Nhập Bất Kỳ Trận Đấu Thực Tế Nào (ESPN Live 20s · UCL/UEL · StatsBomb)"
                : "Import Any Real Football Match (ESPN 20s Live · UCL/UEL · StatsBomb)"}
            </h2>
            <p className="text-xs text-slate-400 mt-0.5">
              {lang === "vi"
                ? "Trận đang đá trên ESPN sẽ tự động cập nhật tỉ số, thẻ đỏ, phút và dự báo tỉ số mỗi 20 giây."
                : "In-play ESPN matches automatically poll every 20 seconds to recalculate live win & exact scoreline probabilities."}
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

        {/* 3-Tab Switcher */}
        <div className="grid grid-cols-3 gap-1 p-1 rounded-xl surface-subtle text-xs">
          <button
            type="button"
            id="import-tab-espn-url"
            onClick={() => setTab("espn_url")}
            className={`py-2 px-2 rounded-lg font-bold inline-flex items-center justify-center gap-1.5 transition ${
              tab === "espn_url" ? "bg-emerald-500 text-slate-950" : "text-slate-400 hover:text-white"
            }`}
          >
            <Link2 className="w-3.5 h-3.5" />
            <span>ESPN ID / URL</span>
          </button>
          <button
            type="button"
            id="import-tab-multi-sync"
            onClick={() => setTab("multi_sync")}
            className={`py-2 px-2 rounded-lg font-bold inline-flex items-center justify-center gap-1.5 transition ${
              tab === "multi_sync" ? "bg-emerald-500 text-slate-950" : "text-slate-400 hover:text-white"
            }`}
          >
            <Globe className="w-3.5 h-3.5" />
            <span>{lang === "vi" ? "12 Giải Đấu & Ngày" : "12 Leagues & Date"}</span>
          </button>
          <button
            type="button"
            id="import-tab-statsbomb"
            onClick={() => setTab("statsbomb")}
            className={`py-2 px-2 rounded-lg font-bold inline-flex items-center justify-center gap-1.5 transition ${
              tab === "statsbomb" ? "bg-emerald-500 text-slate-950" : "text-slate-400 hover:text-white"
            }`}
          >
            <Database className="w-3.5 h-3.5" />
            <span>StatsBomb Open Data</span>
          </button>
        </div>

        {errorMsg && (
          <div className="rounded-xl p-3 bg-rose-500/15 border border-rose-500/40 text-xs text-rose-200">
            {errorMsg}
          </div>
        )}

        {/* Tab 1: Direct ESPN Event ID / URL */}
        {tab === "espn_url" && (
          <form onSubmit={(e) => void handleImportEspn(e)} className="space-y-3 text-xs">
            <label className="block space-y-1.5">
              <span className="text-slate-300 font-semibold">
                {lang === "vi"
                  ? "Dán đường dẫn trận đấu ESPN hoặc mã gameId (mọi giải đấu toàn cầu):"
                  : "Paste any ESPN Soccer Match URL or numeric Event ID (all global competitions):"}
              </span>
              <input
                type="text"
                id="espn-url-or-id-input"
                value={espnInput}
                onChange={(e) => setEspnInput(e.target.value)}
                placeholder="https://www.espn.com/soccer/match/_/gameId/704279/... or 704279"
                className="w-full rounded-xl px-3.5 py-2.5 bg-slate-950 border border-slate-800 text-white font-mono"
              />
            </label>
            <div className="rounded-xl p-3 surface-subtle text-[11px] text-slate-400 space-y-1">
              <div>
                • {lang === "vi"
                  ? "Tự động lấy đội hình 20+ cầu thủ, bàn thắng, thẻ đỏ, thống kê trận & BXH giải đấu để tính λ₀."
                  : "Automatically extracts 20+ squad rosters, goals, red cards, boxscore stats & league standings priors (λ₀)."}
              </div>
              <div>
                • {lang === "vi"
                  ? "Trận đang LIVE sẽ tự động làm mới mỗi 20 giây (không dùng cache 1 giờ)."
                  : "LIVE in-play matches auto-poll every 20 seconds (1-hour Redis cache is used only for finished/scheduled games)."}
              </div>
            </div>
            <button
              type="submit"
              id="submit-espn-import-btn"
              disabled={busy || !espnInput.trim()}
              className="w-full py-2.5 rounded-xl bg-emerald-500 text-slate-950 font-bold hover:bg-emerald-400 transition disabled:opacity-50"
            >
              {busy
                ? lang === "vi"
                  ? "Đang tải dữ liệu trận đấu..."
                  : "Importing ESPN Match..."
                : lang === "vi"
                ? "Nhập Trận Đấu & Mở Phòng Phân Tích"
                : "Import Match & Open Tactical Room"}
            </button>
          </form>
        )}

        {/* Tab 2: 12-Competition Sync + Matchday Date */}
        {tab === "multi_sync" && (
          <div className="space-y-3.5 text-xs">
            <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
              {ESPN_COMP_OPTIONS.map((c) => {
                const checked = selectedSlugs.includes(c.slug);
                return (
                  <button
                    key={c.slug}
                    type="button"
                    onClick={() => toggleSlug(c.slug)}
                    className={`px-2.5 py-2 rounded-xl border text-left font-semibold transition ${
                      checked
                        ? "bg-emerald-500/15 border-emerald-500/45 text-emerald-200"
                        : "surface-subtle border-slate-800 text-slate-400 hover:text-white"
                    }`}
                  >
                    {c.label}
                  </button>
                );
              })}
            </div>

            <label className="block space-y-1">
              <span className="text-slate-300 font-semibold">
                {lang === "vi"
                  ? "Ngày thi đấu tùy chọn (để trống = lịch hôm nay / trực tiếp):"
                  : "Optional Matchday Date (leave blank for today / live scoreboard):"}
              </span>
              <input
                type="date"
                id="sync-date-input"
                value={matchDate}
                onChange={(e) => setMatchDate(e.target.value)}
                className="w-full sm:w-60 rounded-xl px-3 py-2 bg-slate-950 border border-slate-800 text-white font-mono"
              />
            </label>

            <button
              type="button"
              id="run-multi-league-sync-btn"
              disabled={busy}
              onClick={() => void handleMultiSync()}
              className="w-full py-2.5 rounded-xl bg-emerald-500 text-slate-950 font-bold inline-flex items-center justify-center gap-2 hover:bg-emerald-400 transition disabled:opacity-50"
            >
              <RefreshCw className={`w-4 h-4 ${busy ? "animate-spin" : ""}`} />
              <span>
                {lang === "vi"
                  ? `Đồng Bộ ${selectedSlugs.length} Giải Đấu Vào Sảnh`
                  : `Sync ${selectedSlugs.length} Competitions to Lobby`}
              </span>
            </button>
          </div>
        )}

        {/* Tab 3: StatsBomb Open Data Browser */}
        {tab === "statsbomb" && (
          <div className="space-y-3 text-xs">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              <select
                id="statsbomb-season-select"
                value={sbSeasonIdx}
                onChange={(e) => setSbSeasonIdx(Number(e.target.value))}
                className="rounded-xl px-3 py-2 bg-slate-950 border border-slate-800 text-white font-semibold"
              >
                {SB_SEASONS.map((s, idx) => (
                  <option key={`${s.compId}-${s.seasonId}`} value={idx}>
                    {s.label}
                  </option>
                ))}
              </select>
              <div className="relative">
                <Search className="w-3.5 h-3.5 text-slate-500 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  value={sbSearch}
                  onChange={(e) => setSbSearch(e.target.value)}
                  placeholder={lang === "vi" ? "Tìm đội hoặc vòng đấu..." : "Filter teams or stage..."}
                  className="w-full rounded-xl pl-8 pr-3 py-2 bg-slate-950 border border-slate-800 text-white"
                />
              </div>
            </div>

            <div className="max-h-72 overflow-y-auto space-y-1.5 pr-1">
              {filteredSb.map((item) => (
                <div
                  key={item.statsbomb_match_id}
                  className="rounded-xl px-3 py-2.5 surface-subtle flex items-center justify-between gap-2"
                >
                  <div className="min-w-0">
                    <div className="font-bold text-white truncate">
                      {item.home_team}{" "}
                      <span className="font-mono text-emerald-400">
                        {item.home_score}–{item.away_score}
                      </span>{" "}
                      {item.away_team}
                    </div>
                    <div className="text-[11px] text-slate-400">
                      {item.stage} · {item.match_date} · ID #{item.statsbomb_match_id}
                    </div>
                  </div>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void handleImportStatsBomb(item)}
                    className="px-3 py-1.5 rounded-lg bg-emerald-500/20 border border-emerald-500/40 text-emerald-300 hover:bg-emerald-500 hover:text-slate-950 font-bold shrink-0 transition"
                  >
                    {lang === "vi" ? "Mở trận" : "Load"}
                  </button>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
