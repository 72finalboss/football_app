"use client";

import React, { useEffect, useState } from "react";
import {
  AnimatePresence,
  MotionConfig,
  motion,
  useSpring,
  useTransform,
} from "framer-motion";

export const SPRING_SNAPPY = {
  type: "spring" as const,
  stiffness: 420,
  damping: 32,
  mass: 0.8,
};

export const SPRING_SMOOTH = {
  type: "spring" as const,
  stiffness: 320,
  damping: 30,
  mass: 0.9,
};

export const EASE_EDITORIAL: [number, number, number, number] = [0.22, 1, 0.36, 1];

export function MotionProvider({ children }: { children: React.ReactNode }) {
  return <MotionConfig reducedMotion="user">{children}</MotionConfig>;
}

interface AnimatedNumberProps {
  value: number;
  decimals?: number;
  prefix?: string;
  suffix?: string;
  className?: string;
}

/** Spring-interpolated numeric counter (percentages, xG, minutes). */
export function AnimatedNumber({
  value,
  decimals = 1,
  prefix = "",
  suffix = "",
  className = "",
}: AnimatedNumberProps) {
  const spring = useSpring(value, { stiffness: 180, damping: 24, mass: 0.65 });
  const formatted = useTransform(spring, (latest) => {
    const safe = Number.isFinite(latest) ? latest : value;
    return `${prefix}${safe.toFixed(decimals)}${suffix}`;
  });
  const [display, setDisplay] = useState(`${prefix}${value.toFixed(decimals)}${suffix}`);

  useEffect(() => {
    spring.set(value);
  }, [spring, value]);

  useEffect(() => {
    return formatted.on("change", (v) => setDisplay(v));
  }, [formatted]);

  return <span className={`tabular-nums ${className}`}>{display}</span>;
}

interface ScoreDigitProps {
  value: number;
  className?: string;
}

/** Vertical odometer flip digit for live match goals. */
export function ScoreDigit({ value, className = "" }: ScoreDigitProps) {
  return (
    <span className={`relative inline-flex overflow-hidden h-[1.15em] items-center justify-center ${className}`}>
      <AnimatePresence mode="popLayout" initial={false}>
        <motion.span
          key={value}
          initial={{ y: "65%", opacity: 0, filter: "blur(4px)" }}
          animate={{ y: "0%", opacity: 1, filter: "blur(0px)" }}
          exit={{ y: "-65%", opacity: 0, filter: "blur(4px)" }}
          transition={SPRING_SNAPPY}
          className="inline-block tabular-nums leading-none"
        >
          {value}
        </motion.span>
      </AnimatePresence>
    </span>
  );
}

interface LivePulseWaveProps {
  triggerKey: string | number;
  tone?: "emerald" | "amber" | "rose";
}

/** Expanding ring triggered when a goal or red card fires. */
export function LivePulseWave({ triggerKey, tone = "emerald" }: LivePulseWaveProps) {
  const ringColor =
    tone === "rose"
      ? "border-rose-400/50"
      : tone === "amber"
      ? "border-amber-400/50"
      : "border-emerald-400/50";

  return (
    <AnimatePresence>
      <motion.span
        key={String(triggerKey)}
        initial={{ scale: 0.72, opacity: 0.7 }}
        animate={{ scale: 1.9, opacity: 0 }}
        exit={{ opacity: 0 }}
        transition={{ duration: 0.75, ease: EASE_EDITORIAL }}
        className={`pointer-events-none absolute inset-0 rounded-full border ${ringColor}`}
      />
    </AnimatePresence>
  );
}

function useEscapeToClose(open: boolean, onClose: () => void) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);
}

interface MotionModalProps {
  open: boolean;
  onClose: () => void;
  id?: string;
  maxWidthClass?: string;
  children: React.ReactNode;
}

export function MotionModal({
  open,
  onClose,
  id,
  maxWidthClass = "max-w-2xl",
  children,
}: MotionModalProps) {
  useEscapeToClose(open, onClose);

  return (
    <AnimatePresence>
      {open && (
        <motion.div
          key="modal-backdrop"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.2, ease: "easeOut" }}
          onClick={(e) => {
            if (e.target === e.currentTarget) onClose();
          }}
          className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/75 backdrop-blur-md"
        >
          <motion.div
            id={id}
            initial={{ opacity: 0, scale: 0.96, y: 12 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.97, y: 8 }}
            transition={SPRING_SNAPPY}
            className={`surface-elevated rounded-2xl ${maxWidthClass} w-full p-5 sm:p-6 max-h-[90vh] overflow-y-auto`}
          >
            {children}
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}

interface MotionSlideDrawerProps {
  open: boolean;
  onClose: () => void;
  children: React.ReactNode;
}

/** Tailwind's `lg` breakpoint; false until mounted. */
function useIsDesktop(): boolean {
  const [desktop, setDesktop] = useState(false);
  useEffect(() => {
    const query = window.matchMedia("(min-width: 1024px)");
    const update = () => setDesktop(query.matches);
    update();
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);
  return desktop;
}

/**
 * Slide-over drawer: right edge on desktop, bottom sheet on mobile. Only the one shown is mounted: two copies of the
 * content would share its element ids and its animated tab highlight.
 */
export function MotionSlideDrawer({ open, onClose, children }: MotionSlideDrawerProps) {
  useEscapeToClose(open, onClose);
  const desktop = useIsDesktop();

  return (
    <AnimatePresence>
      {open && (
        <motion.div
          key="drawer-overlay"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.2 }}
          onClick={(e) => {
            if (e.target === e.currentTarget) onClose();
          }}
          className="fixed inset-0 z-50 flex flex-col justify-end lg:flex-row lg:justify-end bg-black/65 backdrop-blur-sm"
        >
          {desktop ? (
          <motion.div
            key="side"
            initial={{ x: "100%", opacity: 0.6 }}
            animate={{ x: 0, opacity: 1 }}
            exit={{ x: "100%", opacity: 0.4 }}
            transition={SPRING_SMOOTH}
            className="flex w-full max-w-[440px] h-full border-l border-white/[0.08] bg-[#0B0D11]/95 backdrop-blur-xl shadow-2xl overflow-y-auto"
          >
            <div className="w-full p-5">{children}</div>
          </motion.div>
          ) : (
          <motion.div
            key="sheet"
            initial={{ y: "100%" }}
            animate={{ y: 0 }}
            exit={{ y: "100%" }}
            transition={SPRING_SMOOTH}
            className="w-full max-h-[86vh] overflow-y-auto rounded-t-3xl border-t border-white/[0.1] bg-[#0B0D11]/98 backdrop-blur-xl shadow-2xl p-4 pb-6"
          >
            <div className="w-10 h-1 rounded-full bg-white/15 mx-auto mb-3" />
            {children}
          </motion.div>
          )}
        </motion.div>
      )}
    </AnimatePresence>
  );
}

export const staggerContainerVariants = {
  hidden: { opacity: 0 },
  visible: {
    opacity: 1,
    transition: {
      staggerChildren: 0.045,
      delayChildren: 0.02,
    },
  },
};

export const staggerItemVariants = {
  hidden: { opacity: 0, y: 10 },
  visible: {
    opacity: 1,
    y: 0,
    transition: { duration: 0.28, ease: EASE_EDITORIAL },
  },
};
