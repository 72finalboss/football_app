"use client";

import React, { useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { AnimatePresence, motion } from "framer-motion";
import { Database, Globe, Link2, RefreshCw, Search, X } from "lucide-react";
import {
  EASE_EDITORIAL,
  MotionModal,
  SPRING_SNAPPY,
} from "@/components/motion/MotionPrimitives";
import {
  fetchLiveFeedStatus,
  fetchStatsBombCatalog,
  fetchStatsBombCompetitions,
  importEspnMatch,
  importStatsBombMatch,
  syncExternalMatches,
} from "@/lib/apiClient";
import { getOfflineStatsBombSeasons } from "@/lib/localEngineFallback";
import { useMatchStore } from "@/store/useMatchStore";
import type { StatsBombCatalogEntry, StatsBombSeasonEntry } from "@/types/match";

interface RealDataImportModalProps {
  open: boolean;
  onClose: () => void;
}

type CompGroup = "top5" | "euro_club" | "cups_global" | "americas_asia" | "intl";

const ESPN_COMP_OPTIONS: { slug: string; label: string; group: CompGroup }[] = [
  { slug: "eng.1", label: "Premier League", group: "top5" },
  { slug: "esp.1", label: "La Liga", group: "top5" },
  { slug: "ita.1", label: "Serie A", group: "top5" },
  { slug: "ger.1", label: "Bundesliga", group: "top5" },
  { slug: "fra.1", label: "Ligue 1", group: "top5" },
  { slug: "uefa.champions", label: "UEFA Champions League", group: "cups_global" },
  { slug: "uefa.europa", label: "UEFA Europa League", group: "cups_global" },
  { slug: "uefa.europa.conf", label: "UEFA Conference League", group: "cups_global" },
  { slug: "ned.1", label: "Eredivisie", group: "euro_club" },
  { slug: "por.1", label: "Primeira Liga", group: "euro_club" },
  { slug: "eng.2", label: "EFL Championship", group: "euro_club" },
  { slug: "sco.1", label: "Scottish Premiership", group: "euro_club" },
  { slug: "bel.1", label: "Belgian Pro League", group: "euro_club" },
  { slug: "tur.1", label: "Turkish Süper Lig", group: "euro_club" },
  { slug: "conmebol.libertadores", label: "Copa Libertadores", group: "cups_global" },
  { slug: "conmebol.sudamericana", label: "Copa Sudamericana", group: "cups_global" },
  { slug: "afc.champions", label: "AFC Champions League", group: "cups_global" },
  { slug: "concacaf.champions", label: "Concacaf Champions Cup", group: "cups_global" },
  { slug: "fifa.cwc", label: "FIFA Club World Cup", group: "cups_global" },
  { slug: "usa.1", label: "MLS (USA)", group: "americas_asia" },
  { slug: "mex.1", label: "Liga MX", group: "americas_asia" },
  { slug: "bra.1", label: "Brasileirão Série A", group: "americas_asia" },
  { slug: "arg.1", label: "Argentine Liga Prof.", group: "americas_asia" },
  { slug: "jpn.1", label: "J1 League (Japan)", group: "americas_asia" },
  { slug: "ksa.1", label: "Saudi Pro League", group: "americas_asia" },
  { slug: "aus.1", label: "A-League Men", group: "americas_asia" },
  { slug: "uefa.euro", label: "UEFA Euro", group: "intl" },
  { slug: "conmebol.america", label: "Copa América", group: "intl" },
  { slug: "uefa.nations", label: "UEFA Nations League", group: "intl" },
  { slug: "fifa.worldq.uefa", label: "WC Qualifiers (UEFA)", group: "intl" },
  { slug: "fifa.worldq.conmebol", label: "WC Qualifiers (CONMEBOL)", group: "intl" },
  { slug: "fifa.friendly", label: "International Friendlies", group: "intl" },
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
  const [espnFilter, setEspnFilter] = useState("");
  const [matchDate, setMatchDate] = useState("");

  const [sbSeasons, setSbSeasons] = useState<StatsBombSeasonEntry[]>(() =>
    getOfflineStatsBombSeasons()
  );
  const [sbSeasonKey, setSbSeasonKey] = useState("55:282");
  const [sbSeasonSearch, setSbSeasonSearch] = useState("");
  const [sbCatalog, setSbCatalog] = useState<StatsBombCatalogEntry[]>([]);
  const [sbSearch, setSbSearch] = useState("");
  const [busy, setBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");

  useEffect(() => {
    if (!open || tab !== "statsbomb") return;
    let active = true;
    void fetchStatsBombCompetitions().then((items) => {
      if (active && items.length > 0) {
        setSbSeasons(items);
      }
    });
    return () => {
      active = false;
    };
  }, [open, tab]);

  const filteredSeasons = useMemo(() => {
    const q = sbSeasonSearch.trim().toLowerCase();
    const list = q
      ? sbSeasons.filter((s) =>
          `${s.label} ${s.country_name} ${s.competition_name} ${s.season_name} ${s.competition_gender}`
            .toLowerCase()
            .includes(q)
        )
      : sbSeasons;
    if (list.length > 0 && !list.some((s) => `${s.competition_id}:${s.season_id}` === sbSeasonKey)) {
      return list;
    }
    return list;
  }, [sbSeasons, sbSeasonSearch, sbSeasonKey]);

  useEffect(() => {
    if (!open || tab !== "statsbomb") return;
    const activeSeason =
      sbSeasons.find((s) => `${s.competition_id}:${s.season_id}` === sbSeasonKey) ?? sbSeasons[0];
    if (!activeSeason) return;
    let active = true;
    setBusy(true);
    void fetchStatsBombCatalog(activeSeason.competition_id, activeSeason.season_id)
      .then((items) => {
        if (active) setSbCatalog(items);
      })
      .finally(() => {
        if (active) setBusy(false);
      });
    return () => {
      active = false;
    };
  }, [open, tab, sbSeasonKey, sbSeasons]);

  const toggleSlug = (slug: string) => {
    setSelectedSlugs((prev) =>
      prev.includes(slug) ? prev.filter((s) => s !== slug) : [...prev, slug]
    );
  };

  const applySlugPreset = (slugs: string[]) => {
    setSelectedSlugs(slugs);
  };

  const filteredEspnComps = useMemo(() => {
    const q = espnFilter.trim().toLowerCase();
    if (!q) return ESPN_COMP_OPTIONS;
    return ESPN_COMP_OPTIONS.filter(
      (c) => c.label.toLowerCase().includes(q) || c.slug.toLowerCase().includes(q)
    );
  }, [espnFilter]);

  const handleImportEspn = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!espnInput.trim() || busy) return;
    setBusy(true);
    setErrorMsg("");
    try {
      const res = await importEspnMatch(espnInput.trim());
      const imported = res.data;
      if (!imported) {
        setErrorMsg(
          res.error && !res.error.startsWith("Could not resolve")
            ? res.error
            : lang === "vi"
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
      const res = await syncExternalMatches({
        leagues: selectedSlugs.length > 0 ? selectedSlugs : undefined,
        date: ymd,
      });
      if (!res.data) {
        setErrorMsg(res.error ?? (lang === "vi" ? "Đồng bộ thất bại." : "Sync failed."));
        return;
      }
      const external = res.data.filter((m) => m.mode === "external").length;
      setMatches(res.data);
      if (external === 0) {
        const status = await fetchLiveFeedStatus();
        const hint = status ? (lang === "vi" ? status.hint_vi : status.hint_en) : null;
        setErrorMsg(
          hint ??
            (lang === "vi"
              ? "Không có trận nào của các giải đã chọn trong ngày này."
              : "No fixtures for the selected competitions on that day.")
        );
        return;
      }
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
      const state = res.data;
      if (!state) {
        setErrorMsg(
          (lang === "vi" ? "Không nhập được trận StatsBomb: " : "StatsBomb import failed: ") + (res.error ?? "")
        );
        return;
      }
      setFullState(state);
      onClose();
      const targetHref = entry.is_bundled
        ? `/match/${state.match.match_id}`
        : `/match/custom?id=${encodeURIComponent(state.match.match_id)}`;
      router.push(targetHref);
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
      label: lang === "vi" ? "32 Giải & Ngày" : "32 Leagues & Date",
      icon: <Globe className="w-3.5 h-3.5" />,
    },
    {
      id: "statsbomb",
      domId: "import-tab-statsbomb",
      label: `StatsBomb (${sbSeasons.length})`,
      icon: <Database className="w-3.5 h-3.5" />,
    },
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
                ? "32 giải đấu ESPN toàn cầu (polling 20s) + kho Hudl/StatsBomb 80 mùa giải (3,961 trận đấu)."
                : "32 global ESPN competitions (20s live polling) + 80 Hudl/StatsBomb Open Data seasons (3,961 matches)."}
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
              className="space-y-3 text-xs"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="relative flex-1 min-w-[180px]">
                  <Search className="w-3.5 h-3.5 text-[#646B78] absolute left-3 top-1/2 -translate-y-1/2" />
                  <input
                    type="text"
                    id="espn-league-search"
                    value={espnFilter}
                    onChange={(e) => setEspnFilter(e.target.value)}
                    placeholder={lang === "vi" ? "Lọc trong 32 giải đấu..." : "Search 32 leagues..."}
                    className="w-full rounded-xl pl-8 pr-3 py-1.5 bg-[#090A0C] border border-white/[0.1] text-[#F5F6F8] placeholder:text-[#646B78] focus:outline-none focus:border-white/30"
                  />
                </div>
                <div className="flex flex-wrap gap-1.5 text-[11px]">
                  <button
                    type="button"
                    onClick={() =>
                      applySlugPreset([
                        "eng.1",
                        "uefa.champions",
                        "uefa.europa",
                        "esp.1",
                        "ita.1",
                        "ger.1",
                        "fra.1",
                      ])
                    }
                    className="px-2.5 py-1 rounded-full btn-editorial-ghost"
                  >
                    Top 5 + UCL
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      applySlugPreset(
                        ESPN_COMP_OPTIONS.filter(
                          (c) => c.group === "top5" || c.group === "euro_club" || c.slug.startsWith("uefa.")
                        ).map((c) => c.slug)
                      )
                    }
                    className="px-2.5 py-1 rounded-full btn-editorial-ghost"
                  >
                    {lang === "vi" ? "Châu Âu" : "Europe"}
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      applySlugPreset(
                        ESPN_COMP_OPTIONS.filter((c) => c.group === "americas_asia").map((c) => c.slug)
                      )
                    }
                    className="px-2.5 py-1 rounded-full btn-editorial-ghost"
                  >
                    MLS / LatAm / Asia
                  </button>
                  <button
                    type="button"
                    onClick={() => applySlugPreset(ESPN_COMP_OPTIONS.map((c) => c.slug))}
                    className="px-2.5 py-1 rounded-full btn-editorial-ghost text-emerald-400"
                  >
                    All 32
                  </button>
                </div>
              </div>

              <div className="max-h-56 overflow-y-auto pr-1 grid grid-cols-2 sm:grid-cols-3 gap-2">
                {filteredEspnComps.map((c) => {
                  const checked = selectedSlugs.includes(c.slug);
                  return (
                    <button
                      key={c.slug}
                      type="button"
                      onClick={() => toggleSlug(c.slug)}
                      className={`px-2.5 py-2 rounded-xl border text-left font-medium transition-all ${
                        checked
                          ? "bg-white/[0.09] border-white/[0.24] text-[#F5F6F8]"
                          : "bg-white/[0.02] border-white/[0.06] text-[#9CA3AF] hover:text-white hover:border-white/[0.14]"
                      }`}
                    >
                      <span className="inline-flex items-center gap-2 w-full">
                        <span
                          className={`w-1.5 h-1.5 rounded-full shrink-0 transition-colors ${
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
              <div className="grid grid-cols-1 sm:grid-cols-12 gap-2.5">
                <div className="relative sm:col-span-4">
                  <Search className="w-3.5 h-3.5 text-[#646B78] absolute left-3 top-1/2 -translate-y-1/2" />
                  <input
                    type="text"
                    id="statsbomb-season-filter"
                    value={sbSeasonSearch}
                    onChange={(e) => setSbSeasonSearch(e.target.value)}
                    placeholder={lang === "vi" ? `Lọc ${sbSeasons.length} mùa...` : `Filter ${sbSeasons.length} seasons...`}
                    className="w-full rounded-xl pl-8 pr-3 py-2 bg-[#090A0C] border border-white/[0.1] text-[#F5F6F8] placeholder:text-[#646B78] focus:outline-none focus:border-white/30"
                  />
                </div>
                <select
                  id="statsbomb-season-select"
                  value={sbSeasonKey}
                  onChange={(e) => setSbSeasonKey(e.target.value)}
                  className="sm:col-span-4 rounded-xl px-3 py-2 bg-[#090A0C] border border-white/[0.1] text-[#F5F6F8] font-medium focus:outline-none focus:border-white/30"
                >
                  {filteredSeasons.map((s) => (
                    <option
                      key={`${s.competition_id}:${s.season_id}`}
                      value={`${s.competition_id}:${s.season_id}`}
                    >
                      {s.is_featured ? "★ " : ""}
                      {s.label}
                      {s.competition_gender === "female" ? " (W)" : ""}
                    </option>
                  ))}
                </select>
                <div className="relative sm:col-span-4">
                  <Search className="w-3.5 h-3.5 text-[#646B78] absolute left-3 top-1/2 -translate-y-1/2" />
                  <input
                    type="text"
                    id="statsbomb-match-search"
                    value={sbSearch}
                    onChange={(e) => setSbSearch(e.target.value)}
                    placeholder={lang === "vi" ? "Tìm đội / vòng..." : "Filter match / stage..."}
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
