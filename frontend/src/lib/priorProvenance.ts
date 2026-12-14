import type { Language, PreMatchPriorInfo } from "@/types/match";

type PriorSource = PreMatchPriorInfo["source"];

const LABELS: Record<PriorSource, { vi: string; en: string; long_vi: string; long_en: string }> = {
  intl_elo_glm: {
    vi: "Elo×GLM ĐTQG",
    en: "national Elo×GLM",
    long_vi: "Elo × GLM đội tuyển quốc gia (kết quả quốc tế trước giờ bóng lăn)",
    long_en: "National-team Elo × GLM ratings (international results before kick-off)",
  },
  club_elo_glm: {
    vi: "Elo×GLM CLB",
    en: "club Elo×GLM",
    long_vi: "Elo × GLM câu lạc bộ (kết quả giải quốc nội trước giờ bóng lăn)",
    long_en: "Club Elo × GLM ratings (league results before kick-off)",
  },
  club_cup_only: {
    vi: "KQ cúp châu Âu",
    en: "cup-only rating",
    long_vi: "Đánh giá từ kết quả cúp châu Âu (CLB thuộc quốc gia chưa có dữ liệu giải quốc nội)",
    long_en: "Rated from European cup results (a club from a country without league data)",
  },
  standings: {
    vi: "BXH hiện tại",
    en: "league table",
    long_vi: "Bảng xếp hạng hiện tại của nguồn dữ liệu (bàn thắng / bàn thua mỗi trận)",
    long_en: "The feed's current league table (goals for / against per match)",
  },
  season_history: {
    vi: "KQ mùa giải",
    en: "season results",
    long_vi: "Các trận trước đó của giải đấu trong mùa này",
    long_en: "Earlier fixtures of this competition-season",
  },
  fallback: {
    vi: "trung bình",
    en: "average",
    long_vi: "Không có dữ liệu riêng cho hai đội: số bàn trung bình đã hiệu chỉnh",
    long_en: "No team-specific data: calibrated average goals",
  },
};

const MONTHS_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "2026-12-13" -> "13/12/2026" (vi) or "13 Dec 2026" (en); anything else is returned as given. */
export function formatDataDate(iso: string, lang: Language): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
  if (!m) return iso;
  const [, y, mo, d] = m;
  return lang === "vi" ? `${d}/${mo}/${y}` : `${Number(d)} ${MONTHS_EN[Number(mo) - 1]} ${y}`;
}

/** Short label of a prior source; a key the UI does not know (an older ledger row) is shown as stored. */
export function priorSourceLabel(source: string, lang: Language): string {
  return Object.hasOwn(LABELS, source) ? LABELS[source as PriorSource][lang] : source;
}

/** True when the rates carry no team-specific information. */
export function isWeakPrior(prior: PreMatchPriorInfo): boolean {
  return prior.source === "fallback";
}

/** Short tag: "club Elo×GLM · to 13 Dec 2026". */
export function priorTagText(prior: PreMatchPriorInfo, lang: Language): string {
  const label = priorSourceLabel(prior.source, lang);
  if (!prior.results_through) return label;
  return `${label} · ${lang === "vi" ? "đến" : "to"} ${formatDataDate(prior.results_through, lang)}`;
}

/** Tooltip: what the source is and how recent each part of its data is. */
export function priorTagTitle(prior: PreMatchPriorInfo, lang: Language): string {
  const vi = lang === "vi";
  const lines = [`${vi ? "Tỉ lệ bàn thắng trước trận" : "Pre-match goal rates"}: ${LABELS[prior.source][vi ? "long_vi" : "long_en"]}`];
  if (prior.results_through) {
    lines.push(`${vi ? "Kết quả đến ngày" : "Results up to"} ${formatDataDate(prior.results_through, lang)}`);
  }
  if (prior.cup_results_through) {
    lines.push(
      `${vi ? "Kết quả cúp châu Âu đến ngày" : "European cup results up to"} ${formatDataDate(prior.cup_results_through, lang)}`
    );
  }
  return lines.join("\n");
}
