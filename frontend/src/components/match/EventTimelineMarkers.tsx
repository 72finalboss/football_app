"use client";

import React, { useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { EASE_EDITORIAL } from "@/components/motion/MotionPrimitives";
import { eventMinuteLabel } from "@/lib/offline/engine";
import { formatPct, formatSignedDelta } from "@/lib/probabilityFormatters";
import { useMatchStore } from "@/store/useMatchStore";
import type { EventTimelineMarker } from "@/types/match";

interface EventTimelineMarkersProps {
  markers: EventTimelineMarker[];
  regularMinutes?: number;
  /** an event was picked: its minute is now previewed */
  onPick?: () => void;
}

export function EventTimelineMarkers({
  markers,
  regularMinutes = 90,
  onPick,
}: EventTimelineMarkersProps) {
  const lang = useMatchStore((s) => s.lang);
  const setScrubbedMinute = useMatchStore((s) => s.setScrubbedMinute);
  const [selectedId, setSelectedId] = useState<string | null>(null);

  if (markers.length === 0) return null;

  const selected = markers.find((m) => m.event.id === selectedId) ?? null;

  return (
    <div className="space-y-2.5">
      <div className="flex items-center gap-1.5 overflow-x-auto pb-1">
        {markers.map((m) => {
          const evMin = m.event.minute + m.event.added_minute;
          const isGoal = m.event.type === "goal";
          const isActive = m.event.id === selectedId;
          const swing = m.event.team === "home" ? m.home_win_swing : m.away_win_swing;

          return (
            <button
              key={m.event.id}
              type="button"
              onClick={() => {
                const next = isActive ? null : m.event.id;
                setSelectedId(next);
                if (!next) return;
                setScrubbedMinute(evMin);
                onPick?.();
              }}
              className={`shrink-0 inline-flex items-center gap-2 px-3 py-1.5 rounded-full text-[11px] border transition ${
                isActive
                  ? "bg-white/[0.1] border-white/25 text-[#F5F6F8]"
                  : "bg-white/[0.02] border-white/[0.07] text-[#9CA3AF] hover:text-white hover:border-white/[0.15]"
              }`}
            >
              <span
                className={`w-1.5 h-1.5 rounded-full ${
                  isGoal ? "bg-emerald-400" : "bg-rose-500"
                }`}
              />
              <span className="font-mono tabular-nums text-[#F5F6F8]">
                {eventMinuteLabel(m.event.id, evMin, regularMinutes)}
              </span>
              <span className="truncate max-w-[110px]">{m.event.player}</span>
              <span
                className={`font-mono tabular-nums ${
                  swing >= 0 ? "text-emerald-400" : "text-rose-400"
                }`}
              >
                {formatSignedDelta(swing)}
              </span>
            </button>
          );
        })}
      </div>

      <AnimatePresence initial={false}>
        {selected && (
          <motion.div
            key={selected.event.id}
            initial={{ opacity: 0, y: 4, height: 0 }}
            animate={{ opacity: 1, y: 0, height: "auto" }}
            exit={{ opacity: 0, y: -2, height: 0 }}
            transition={{ duration: 0.2, ease: EASE_EDITORIAL }}
            className="overflow-hidden"
          >
            <div className="pt-2.5 hairline-t flex flex-wrap items-center justify-between gap-2 text-xs">
              <div className="text-[#D1D5DB]">
                {lang === "vi" ? selected.summary_vi : selected.summary_en}
              </div>
              <div className="flex items-center gap-3 font-mono tabular-nums text-[11px] text-[#646B78]">
                <span>
                  H {formatPct(selected.prob_before.home_win)} →{" "}
                  <strong className="text-emerald-400 font-medium">
                    {formatPct(selected.prob_after.home_win)}
                  </strong>
                </span>
                <span>
                  D {formatPct(selected.prob_before.draw)} →{" "}
                  <strong className="text-[#E5E7EB] font-medium">
                    {formatPct(selected.prob_after.draw)}
                  </strong>
                </span>
                <span>
                  A {formatPct(selected.prob_before.away_win)} →{" "}
                  <strong className="text-amber-400 font-medium">
                    {formatPct(selected.prob_after.away_win)}
                  </strong>
                </span>
              </div>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
