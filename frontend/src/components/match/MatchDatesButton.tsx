"use client";

import React, { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { CalendarDays, Check, ChevronDown } from "lucide-react";
import { SPRING_SNAPPY } from "@/components/motion/MotionPrimitives";
import { dayOf, RANGE_DAYS, sinceOf, type DateOrder, type DateRange, type MatchDates } from "@/lib/matchDates";
import type { Language } from "@/types/match";

function rangeLabel(range: DateRange, lang: Language): string {
  const vi = lang === "vi";
  if (range === "all") return vi ? "Tất cả các ngày" : "All dates";
  if (range === 0) return vi ? "Từ hôm nay" : "From today";
  if (typeof range === "number") return vi ? `${range} ngày qua` : `Last ${range} days`;
  const day = sinceOf(range)?.toLocaleDateString(vi ? "vi-VN" : "en-GB") ?? range;
  return vi ? `Từ ${day}` : `From ${day}`;
}

const ORDERS: { id: DateOrder; vi: string; en: string }[] = [
  { id: "newest", vi: "Mới nhất trước", en: "Newest first" },
  { id: "oldest", vi: "Cũ nhất trước", en: "Oldest first" },
];

/** How far back the lobby goes, and in what order. */
export function MatchDatesButton({
  dates,
  onChange,
  lang,
}: {
  dates: MatchDates;
  onChange: (dates: MatchDates) => void;
  lang: Language;
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (!ref.current?.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const since = typeof dates.range === "number" ? sinceOf(dates.range) : null;
  const firstDay = since ? dayOf(since) : dates.range === "all" ? "" : String(dates.range);
  const row = "w-full flex items-center justify-between px-3 py-2 rounded-xl text-left hover:bg-white/[0.06] transition";

  return (
    <div className="relative shrink-0" ref={ref}>
      <button
        type="button"
        id="match-dates-btn"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className="inline-flex items-center gap-1.5 text-xs font-medium whitespace-nowrap text-[#D1D5DB] hover:text-white transition-colors"
      >
        <CalendarDays className="w-3.5 h-3.5 text-[#9CA3AF]" />
        <span>{rangeLabel(dates.range, lang)}</span>
        <ChevronDown className={`w-3 h-3 transition-transform duration-200 ${open ? "rotate-180" : ""}`} />
      </button>

      <AnimatePresence>
        {open && (
          <motion.div
            initial={{ opacity: 0, y: 8, scale: 0.97 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 6, scale: 0.98 }}
            transition={SPRING_SNAPPY}
            id="match-dates-popover"
            className="absolute left-0 sm:left-auto sm:right-0 mt-2 w-60 rounded-2xl surface-elevated !bg-[#12151C] p-2.5 z-20 text-xs text-[#E5E7EB]"
          >
            <p className="px-3 pt-1 pb-1.5 text-[11px] text-[#9CA3AF]">
              {lang === "vi" ? "Hiện các trận" : "Show matches"}
            </p>
            {[...RANGE_DAYS, "all" as const].map((range) => (
              <button
                key={range}
                type="button"
                id={`match-dates-${range}`}
                aria-pressed={dates.range === range}
                onClick={() => {
                  onChange({ ...dates, range });
                  setOpen(false);
                }}
                className={row}
              >
                <span>{rangeLabel(range, lang)}</span>
                {dates.range === range && <Check className="w-3.5 h-3.5 text-emerald-400" />}
              </button>
            ))}
            <label className="flex items-center justify-between gap-3 px-3 py-2">
              <span>{lang === "vi" ? "Từ ngày" : "From"}</span>
              <input
                type="date"
                id="match-dates-from"
                value={firstDay}
                max={dayOf(new Date())}
                onChange={(e) => {
                  if (e.target.value) onChange({ ...dates, range: e.target.value });
                }}
                className="px-2 py-1 rounded-lg bg-white/[0.06] text-[#F5F6F8] [color-scheme:dark] focus:outline-none focus:ring-1 focus:ring-white/30"
              />
            </label>

            <div className="my-1.5 hairline-t" />
            {ORDERS.map((o) => (
              <button
                key={o.id}
                type="button"
                id={`match-order-${o.id}`}
                aria-pressed={dates.order === o.id}
                onClick={() => {
                  onChange({ ...dates, order: o.id });
                  setOpen(false);
                }}
                className={row}
              >
                <span>{lang === "vi" ? o.vi : o.en}</span>
                {dates.order === o.id && <Check className="w-3.5 h-3.5 text-emerald-400" />}
              </button>
            ))}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
