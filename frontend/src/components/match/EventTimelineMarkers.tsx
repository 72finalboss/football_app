"use client";

import React, { useState } from "react";
import { formatMinuteDisplay, formatPct, formatSignedDelta } from "@/lib/probabilityFormatters";
import { useMatchStore } from "@/store/useMatchStore";
import type { EventTimelineMarker } from "@/types/match";

interface EventTimelineMarkersProps {
  markers: EventTimelineMarker[];
  regularMinutes?: number;
}

export function EventTimelineMarkers({
  markers,
  regularMinutes = 90,
}: EventTimelineMarkersProps) {
  const lang = useMatchStore((s) => s.lang);
  const setScrubbedMinute = useMatchStore((s) => s.setScrubbedMinute);
  const [selectedId, setSelectedId] = useState<string | null>(null);

  if (markers.length === 0) return null;

  const selected = markers.find((m) => m.event.id === selectedId) ?? null;

  return (
    <div className="space-y-2">
      {/* Horizontal scrollable pill strip of Goal & Red Card turning points */}
      <div className="flex items-center gap-2 overflow-x-auto pb-1">
        {markers.map((m) => {
          const evMin = m.event.minute + m.event.added_minute;
          const isGoal = m.event.type === "goal";
          const isActive = m.event.id === selectedId;
          const swing =
            m.event.team === "home" ? m.home_win_swing : m.away_win_swing;

          return (
            <button
              key={m.event.id}
              type="button"
              onClick={() => {
                const next = isActive ? null : m.event.id;
                setSelectedId(next);
                if (next) setScrubbedMinute(evMin);
              }}
              className={`shrink-0 inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs border transition ${
                isActive
                  ? "bg-slate-800 border-emerald-400/60 text-white"
                  : "surface-subtle text-slate-300 hover:text-white hover:border-slate-600"
              }`}
            >
              <span>{isGoal ? "⚽" : "🟥"}</span>
              <span className="font-mono font-semibold tabular-nums">
                {formatMinuteDisplay(evMin, regularMinutes)}
              </span>
              <span className="truncate max-w-[110px] font-medium">
                {m.event.player}
              </span>
              <span
                className={`font-mono tabular-nums font-semibold ${
                  swing >= 0 ? "text-emerald-400" : "text-red-400"
                }`}
              >
                {formatSignedDelta(swing)}
              </span>
            </button>
          );
        })}
      </div>

      {/* Selected Marker Popover Card */}
      {selected && (
        <div className="rounded-xl p-3 bg-slate-900/95 border border-slate-700/80 flex flex-wrap items-center justify-between gap-2 text-xs">
          <div className="text-slate-200 font-medium">
            {lang === "vi" ? selected.summary_vi : selected.summary_en}
          </div>
          <div className="flex items-center gap-3 font-mono tabular-nums text-[11px] text-slate-400">
            <span>
              H: {formatPct(selected.prob_before.home_win)} →{" "}
              <strong className="text-emerald-400">
                {formatPct(selected.prob_after.home_win)}
              </strong>
            </span>
            <span>
              D: {formatPct(selected.prob_before.draw)} →{" "}
              <strong className="text-slate-200">
                {formatPct(selected.prob_after.draw)}
              </strong>
            </span>
            <span>
              A: {formatPct(selected.prob_before.away_win)} →{" "}
              <strong className="text-orange-400">
                {formatPct(selected.prob_after.away_win)}
              </strong>
            </span>
          </div>
        </div>
      )}
    </div>
  );
}
