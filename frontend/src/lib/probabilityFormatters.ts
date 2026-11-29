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

/**
 * Compute background and foreground styling for a cell (i, j) in the 11x11 Score Matrix:
 * - Lower triangle (i > j): Home Win (Emerald #10B981)
 * - Diagonal (i === j): Draw (Amber/Silver #94A3B8 -> #F59E0B)
 * - Upper triangle (i < j): Away Win (Coral-Orange #F97316)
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
      textColor: "rgba(100, 116, 139, 0.35)",
      borderColor: "rgba(51, 65, 85, 0.25)",
    };
  }

  const norm = maxCellProbability > 0 ? Math.min(1, Math.pow(probability / maxCellProbability, 0.62)) : 0;
  const alpha = probability < 0.0005 ? 0.04 : 0.1 + norm * 0.72;

  if (homeGoalsIdx > awayGoalsIdx) {
    return {
      backgroundColor: `rgba(16, 185, 129, ${alpha.toFixed(3)})`,
      textColor: norm > 0.45 ? "#ECFDF5" : "#CBD5E1",
      borderColor: norm > 0.55 ? "rgba(16, 185, 129, 0.55)" : "rgba(148, 163, 184, 0.12)",
    };
  }
  if (homeGoalsIdx === awayGoalsIdx) {
    return {
      backgroundColor: `rgba(245, 158, 11, ${(alpha * 0.85).toFixed(3)})`,
      textColor: norm > 0.45 ? "#FFFBEB" : "#CBD5E1",
      borderColor: norm > 0.55 ? "rgba(245, 158, 11, 0.55)" : "rgba(148, 163, 184, 0.14)",
    };
  }
  return {
    backgroundColor: `rgba(249, 115, 22, ${alpha.toFixed(3)})`,
    textColor: norm > 0.45 ? "#FFF7ED" : "#CBD5E1",
    borderColor: norm > 0.55 ? "rgba(249, 115, 22, 0.55)" : "rgba(148, 163, 184, 0.12)",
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
      backgroundColor: "rgba(15, 23, 42, 0.45)",
      textColor: "rgba(148, 163, 184, 0.45)",
      borderColor: "rgba(148, 163, 184, 0.08)",
    };
  }
  const norm = maxAbsDelta > 0 ? Math.min(1, Math.pow(absVal / maxAbsDelta, 0.65)) : 0;
  const alpha = 0.14 + norm * 0.68;

  if (delta > 0) {
    return {
      backgroundColor: `rgba(16, 185, 129, ${alpha.toFixed(3)})`,
      textColor: "#ECFDF5",
      borderColor: "rgba(16, 185, 129, 0.45)",
    };
  }
  return {
    backgroundColor: `rgba(239, 68, 68, ${alpha.toFixed(3)})`,
    textColor: "#FEF2F2",
    borderColor: "rgba(239, 68, 68, 0.45)",
  };
}
