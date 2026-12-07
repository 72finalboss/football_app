"use client";

import React, { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { AnimatePresence, motion } from "framer-motion";
import { Database, Globe, Link2, RefreshCw, Search, X } from "lucide-react";
import {
  EASE_EDITORIAL,
  MotionModal,
  SPRING_SNAPPY,
} from "@/components/motion/MotionPrimitives";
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

  const tabs: { id: "espn_url" | "multi_sync" | "statsbomb"; domId: string; label: string; icon: React.ReactNode }[] = [
    { id: "espn_url", domId: "import-tab-espn-url", label: "ESPN ID / URL", icon: <Link2 className="w-3.5 h-3.5" /> },
    {
      id: "multi_sync",
      domId: "import-tab-multi-sync",
      label: lang === "vi" ? "12 Giải & Ngày" : "12 Leagues & Date",
      icon: <Globe className="w-3.5 h-3.5" />,
    },
    { id: "statsbomb", domId: "import-tab-statsbomb", label: "StatsBomb Open Data", icon: <Database className="w-3.5 h-3.5" /> },
  ];

  return (
    <MotionModal open={open} onClose={onClose} id="real-data-import-modal" maxWidthClass="max-w-2xl">
      <div className="space-y-5">
        <div className="flex items-start justify-between gap-4">
          <div>
            <h2 className="text-lg font-semibold tracking-tight text-[#F5F6F8]">
              {lang === "vi"
                ? "Nhập trận đấu thực tế"
                : "Import Any Real Football Match"}
            </h2>
            <p className="text-xs text-[#9CA3AF] mt-1">
              {lang === "vi"
                ? "Trận đang LIVE trên ESPN tự động cập nhật tỉ số, thẻ đỏ & dự báo tỉ số mỗi 20 giây."
                : "In-play ESPN matches auto-poll every 20 seconds to recalculate live win & exact scoreline probabilities."}
            </p>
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

        {/* Shared-Element Sliding Tabs */}
        <div className="grid grid-cols-3 gap-1 p-1 rounded-xl bg-white/[0.03] border border-white/[0.07] text-xs">
          {tabs.map((item) => {
            const active = tab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                id={item.domId}
                onClick={() => setTab(item.id)}
                className={`relative z-10 py-2 px-2 rounded-lg font-medium inline-flex items-center justify-center gap-1.5 transition-colors ${
                  active ? "text-[#090A0C]" : "text-[#9CA3AF] hover:text-white"
                }`}
              >
                {active && (
                  <motion.span
                    layoutId="import-modal-tab-pill"
                    transition={SPRING_SNAPPY}
                    className="absolute inset-0 -z-10 rounded-lg bg-[#F5F6F8]"
                  />
                )}
                {item.icon}
                <span className="truncate">{item.label}</span>
              </button>
            );
          })}
        </div>

        {errorMsg && (
          <div className="rounded-xl p-3 bg-rose-500/10 border border-rose-500/25 text-xs text-rose-300">
            {errorMsg}
          </div>
        )}

        <AnimatePresence mode="wait">
          {tab === "espn_url" && (
            <motion.form
              key="espn_url"
              initial={{ opacity: 0, y: 6 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -4 }}
              transition={{ duration: 0.2, ease: EASE_EDITORIAL }}
              onSubmit={(e) => void handleImportEspn(e)}
              className="space-y-4 text-xs"
            >
              <label className="block space-y-2">
                <span className="text-[#D1D5DB] font-medium">
                  {lang === "vi"
                    ? "Dán đường dẫn trận đấu ESPN hoặc mã gameId:"
                    : "Paste any ESPN Soccer Match URL or numeric Event ID:"}
                </span>
                <input
                  type="text"
                  id="espn-url-or-id-input"
                  value={espnInput}
                  onChange={(e) => setEspnInput(e.target.value)}
                  placeholder="https://www.espn.com/soccer/match/_/gameId/704279/... or 704279"
                  className="w-full rounded-xl px-3.5 py-2.5 bg-[#090A0C] border border-white/[0.1] text-[#F5F6F8] placeholder:text-[#646B78] font-mono focus:outline-none focus:border-white/30 transition"
                />
              </label>

              <div className="py-3 hairline-t hairline-b text-[11px] text-[#9CA3AF] space-y-1.5 leading-relaxed">
                <p>
                  {lang === "vi"
                    ? "• Tự động lấy đội hình 20+ cầu thủ, bàn thắng, thẻ đỏ, thống kê trận & BXH giải đấu để tính λ₀."
                    : "• Automatically extracts 20+ squad rosters, goals, red cards, boxscore stats & league standings priors (λ₀)."}
                </p>
                <p>
                  {lang === "vi"
                    ? "• Trận đang LIVE tự động làm mới mỗi 20 giây (cache Redis 1 giờ chỉ áp dụng cho lịch chưa đá / đã kết thúc)."
                    : "• LIVE in-play matches auto-poll every 20 seconds (1-hour Redis cache applies only to finished/scheduled games)."}
                </p>
              </div>

              <button
                type="submit"
                id="submit-espn-import-btn"
                disabled={busy || !espnInput.trim()}
                className="w-full py-2.5 rounded-xl btn-editorial-primary disabled:opacity-40"
              >
                {busy
                  ? lang === "vi"
                    ? "Đang tải dữ liệu..."
                    : "Importing ESPN Match..."
                  : lang === "vi"
                  ? "Nhập trận đấu & Mở phòng phân tích"
                  : "Import Match & Open Tactical Room"}
              </button>
            </motion.form>
          )}

          {tab === "multi_sync" && (
            <motion.div
              key="multi_sync"
              initial={{ opacity: 0, y: 6 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -4 }}
              transition={{ duration: 0.2, ease: EASE_EDITORIAL }}
              className="space-y-4 text-xs"
            >
              <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
                {ESPN_COMP_OPTIONS.map((c) => {
                  const checked = selectedSlugs.includes(c.slug);
                  return (
                    <button
                      key={c.slug}
                      type="button"
                      onClick={() => toggleSlug(c.slug)}
                      className={`px-3 py-2.5 rounded-xl border text-left font-medium transition-all ${
                        checked
                          ? "bg-white/[0.09] border-white/[0.24] text-[#F5F6F8]"
                          : "bg-white/[0.02] border-white/[0.06] text-[#9CA3AF] hover:text-white hover:border-white/[0.14]"
                      }`}
                    >
                      <span className="inline-flex items-center gap-2">
                        <span
                          className={`w-1.5 h-1.5 rounded-full transition-colors ${
                            checked ? "bg-emerald-400" : "bg-white/20"
                          }`}
                        />
                        <span className="truncate">{c.label}</span>
                      </span>
                    </button>
                  );
                })}
              </div>

              <label className="block space-y-1.5">
                <span className="text-[#9CA3AF]">
                  {lang === "vi"
                    ? "Ngày thi đấu tùy chọn (để trống = hôm nay / đang đá):"
                    : "Optional Matchday Date (leave blank for today / live):"}
                </span>
                <input
                  type="date"
                  id="sync-date-input"
                  value={matchDate}
                  onChange={(e) => setMatchDate(e.target.value)}
                  className="w-full sm:w-60 rounded-xl px-3 py-2 bg-[#090A0C] border border-white/[0.1] text-[#F5F6F8] font-mono focus:outline-none focus:border-white/30"
                />
              </label>

              <button
                type="button"
                id="run-multi-league-sync-btn"
                disabled={busy}
                onClick={() => void handleMultiSync()}
                className="w-full py-2.5 rounded-xl btn-editorial-primary inline-flex items-center justify-center gap-2 disabled:opacity-40"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${busy ? "animate-spin" : ""}`} />
                <span>
                  {lang === "vi"
                    ? `Đồng bộ ${selectedSlugs.length} giải đấu vào sảnh`
                    : `Sync ${selectedSlugs.length} Competitions to Lobby`}
                </span>
              </button>
            </motion.div>
          )}

          {tab === "statsbomb" && (
            <motion.div
              key="statsbomb"
              initial={{ opacity: 0, y: 6 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -4 }}
              transition={{ duration: 0.2, ease: EASE_EDITORIAL }}
              className="space-y-3 text-xs"
            >
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                <select
                  id="statsbomb-season-select"
                  value={sbSeasonIdx}
                  onChange={(e) => setSbSeasonIdx(Number(e.target.value))}
                  className="rounded-xl px-3 py-2 bg-[#090A0C] border border-white/[0.1] text-[#F5F6F8] font-medium focus:outline-none focus:border-white/30"
                >
                  {SB_SEASONS.map((s, idx) => (
                    <option key={`${s.compId}-${s.seasonId}`} value={idx}>
                      {s.label}
                    </option>
                  ))}
                </select>
                <div className="relative">
                  <Search className="w-3.5 h-3.5 text-[#646B78] absolute left-3 top-1/2 -translate-y-1/2" />
                  <input
                    type="text"
                    value={sbSearch}
                    onChange={(e) => setSbSearch(e.target.value)}
                    placeholder={lang === "vi" ? "Tìm đội hoặc vòng đấu..." : "Filter teams or stage..."}
                    className="w-full rounded-xl pl-8 pr-3 py-2 bg-[#090A0C] border border-white/[0.1] text-[#F5F6F8] placeholder:text-[#646B78] focus:outline-none focus:border-white/30"
                  />
                </div>
              </div>

              <div className="max-h-72 overflow-y-auto divide-y divide-white/[0.06] pr-1">
                {filteredSb.map((item) => (
                  <div
                    key={item.statsbomb_match_id}
                    className="py-2.5 flex items-center justify-between gap-3"
                  >
                    <div className="min-w-0">
                      <div className="font-medium text-[#F5F6F8] truncate">
                        {item.home_team}{" "}
                        <span className="font-mono text-emerald-400 mx-1">
                          {item.home_score}–{item.away_score}
                        </span>{" "}
                        {item.away_team}
                      </div>
                      <div className="text-[11px] text-[#646B78] mt-0.5">
                        {item.stage} · {item.match_date} · #{item.statsbomb_match_id}
                      </div>
                    </div>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void handleImportStatsBomb(item)}
                      className="px-3 py-1.5 rounded-full btn-editorial-ghost text-[11px] font-medium shrink-0"
                    >
                      {lang === "vi" ? "Mở trận" : "Load"}
                    </button>
                  </div>
                ))}
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </MotionModal>
  );
}
