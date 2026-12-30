export function formatPct(probability: number, decimals = 1): string {
  const clamped = Math.max(0, Math.min(1, probability));
  return `${(clamped * 100).toFixed(decimals)}%`;
}

export function formatSignedDelta(delta: number, decimals = 1): string {
  const pct = delta * 100;
  if (Math.abs(pct) < 0.05) return "0.0%";
  const sign = pct > 0 ? "+" : "";
  return `${sign}${pct.toFixed(decimals)}%`;
}

export function formatMinuteDisplay(minute: number, regularMinutes = 90): string {
  const m = Math.round(minute);
  if (m <= regularMinutes) return `${m}'`;
  return `${regularMinutes}+${m - regularMinutes}'`;
}

/** A match's minute now, "FT" once it is over. */
export function matchMinuteText(match: { status: string; current_minute: number; total_minutes: number }): string {
  return match.status === "ft" ? "FT" : formatMinuteDisplay(match.current_minute, match.total_minutes);
}

/**
 * Compute background and foreground styling for a cell (i, j) in the 11x11 Score Matrix:
 * - Lower triangle (i > j): Home Win (Emerald #10B981)
 * - Diagonal (i === j): Draw (Neutral Ivory/Silver)
 * - Upper triangle (i < j): Away Win (Warm Amber #F59E0B)
 */
export function getScoreCellColors(
  homeGoalsIdx: number,
  awayGoalsIdx: number,
  probability: number,
  maxCellProbability: number,
  isImpossible: boolean
): { backgroundColor: string; textColor: string; borderColor: string } {
  if (isImpossible) {
    return {
      backgroundColor: "transparent",
      textColor: "rgba(255, 255, 255, 0.16)",
      borderColor: "rgba(255, 255, 255, 0.03)",
    };
  }

  const norm = maxCellProbability > 0 ? Math.min(1, Math.pow(probability / maxCellProbability, 0.62)) : 0;
  const alpha = probability < 0.0005 ? 0.025 : 0.06 + norm * 0.46;

  if (homeGoalsIdx > awayGoalsIdx) {
    return {
      backgroundColor: `rgba(16, 185, 129, ${alpha.toFixed(3)})`,
      textColor: norm > 0.45 ? "#F5F6F8" : "#D1D5DB",
      borderColor: norm > 0.6 ? "rgba(16, 185, 129, 0.35)" : "rgba(255, 255, 255, 0.045)",
    };
  }
  if (homeGoalsIdx === awayGoalsIdx) {
    return {
      backgroundColor: `rgba(255, 255, 255, ${(alpha * 0.42).toFixed(3)})`,
      textColor: norm > 0.45 ? "#F5F6F8" : "#D1D5DB",
      borderColor: norm > 0.6 ? "rgba(255, 255, 255, 0.25)" : "rgba(255, 255, 255, 0.05)",
    };
  }
  return {
    backgroundColor: `rgba(245, 158, 11, ${alpha.toFixed(3)})`,
    textColor: norm > 0.45 ? "#FFFBEB" : "#D1D5DB",
    borderColor: norm > 0.6 ? "rgba(245, 158, 11, 0.35)" : "rgba(255, 255, 255, 0.045)",
  };
}

/**
 * Compute diverging color scale for Delta Heatmap Mode (What-If minus Baseline).
 */
export function getDeltaCellColors(
  delta: number,
  maxAbsDelta: number
): { backgroundColor: string; textColor: string; borderColor: string } {
  const absVal = Math.abs(delta);
  if (absVal < 0.0008) {
    return {
      backgroundColor: "rgba(255, 255, 255, 0.02)",
      textColor: "rgba(255, 255, 255, 0.28)",
      borderColor: "rgba(255, 255, 255, 0.04)",
    };
  }
  const norm = maxAbsDelta > 0 ? Math.min(1, Math.pow(absVal / maxAbsDelta, 0.65)) : 0;
  const alpha = 0.1 + norm * 0.48;

  if (delta > 0) {
    return {
      backgroundColor: `rgba(16, 185, 129, ${alpha.toFixed(3)})`,
      textColor: "#ECFDF5",
      borderColor: "rgba(16, 185, 129, 0.35)",
    };
  }
  return {
    backgroundColor: `rgba(244, 63, 94, ${alpha.toFixed(3)})`,
    textColor: "#FFF1F2",
    borderColor: "rgba(244, 63, 94, 0.35)",
  };
}

/** A model metric for display, or "—" when the report doesn't provide it (never a stand-in number). */
export function formatMetric(value: number | null | undefined, decimals: number, scale = 1, suffix = ""): string {
  return value === null || value === undefined || !Number.isFinite(value) ? "—" : `${(value * scale).toFixed(decimals)}${suffix}`;
}

/** A count for display with thousands separators, or "—" when the report doesn't provide it. */
export function formatCount(value: number | null | undefined): string {
  return value === null || value === undefined || !Number.isFinite(value) ? "—" : value.toLocaleString();
}
