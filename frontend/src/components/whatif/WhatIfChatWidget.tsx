"use client";

import React, { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  GitBranch,
  MessageSquare,
  Mic,
  MicOff,
  PanelRight,
  Send,
  Sliders,
  Sparkles,
  X,
} from "lucide-react";
import {
  EASE_EDITORIAL,
  SPRING_SNAPPY,
} from "@/components/motion/MotionPrimitives";
import { ChainedWhatIfBuilder } from "@/components/whatif/ChainedWhatIfBuilder";
import { InteractiveScenarioSliders } from "@/components/whatif/InteractiveScenarioSliders";
import { ProbabilitySwingCard } from "@/components/whatif/ProbabilitySwingCard";
import { QuickScenarioChips } from "@/components/whatif/QuickScenarioChips";
import { useWhatIfSimulator } from "@/hooks/useWhatIfSimulator";
import { t } from "@/lib/i18n";
import { useMatchStore } from "@/store/useMatchStore";
import type { MatchSummary } from "@/types/match";

interface WhatIfChatWidgetProps {
  match: MatchSummary;
  onClose?: () => void;
  onCloseMobile?: () => void;
  isPinnedSide?: boolean;
  onTogglePin?: () => void;
  idPrefix?: string;
}

interface SpeechRecognitionAlternativeLike {
  transcript: string;
}

interface SpeechRecognitionResultLike {
  isFinal: boolean;
  0: SpeechRecognitionAlternativeLike;
}

interface SpeechRecognitionEventLike {
  results: ArrayLike<SpeechRecognitionResultLike>;
}

interface SpeechRecognitionLike {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  onresult: ((ev: SpeechRecognitionEventLike) => void) | null;
  onerror: (() => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
}

type SpeechRecognitionCtor = new () => SpeechRecognitionLike;

export function WhatIfChatWidget({
  match,
  onClose,
  onCloseMobile,
  isPinnedSide = false,
  onTogglePin,
  idPrefix = "drawer",
}: WhatIfChatWidgetProps) {
  const lang = useMatchStore((s) => s.lang);
  const copy = t(lang);

  const {
    loading,
    activeWhatIf,
    whatIfHistory,
    notUnderstood,
    simulateQuestion,
    simulateSliders,
    pinWhatIfToCharts,
  } = useWhatIfSimulator();

  const [tab, setTab] = useState<"chat" | "sliders" | "chain">("chat");
  const [inputText, setInputText] = useState("");
  const [listening, setListening] = useState(false);
  const [voiceHint, setVoiceHint] = useState<string | null>(null);
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);

  const handleClose = onClose ?? onCloseMobile;

  useEffect(() => {
    return () => {
      recognitionRef.current?.stop();
      recognitionRef.current = null;
    };
  }, []);

  const toggleVoiceInput = () => {
    if (listening) {
      recognitionRef.current?.stop();
      setListening(false);
      return;
    }

    const win = window as unknown as {
      SpeechRecognition?: SpeechRecognitionCtor;
      webkitSpeechRecognition?: SpeechRecognitionCtor;
    };
    const SpeechRec = win.SpeechRecognition || win.webkitSpeechRecognition;
    if (!SpeechRec) {
      setVoiceHint(
        lang === "vi"
          ? "Trình duyệt này chưa hỗ trợ Web Speech API — hãy gõ trực tiếp hoặc dùng Chrome/Safari."
          : "Voice dictation requires Chrome, Edge, or Safari Web Speech API — you can type directly."
      );
      setTimeout(() => setVoiceHint(null), 4000);
      return;
    }

    setVoiceHint(null);
    const rec = new SpeechRec();
    rec.lang = lang === "vi" ? "vi-VN" : "en-US";
    rec.interimResults = true;
    rec.continuous = false;

    let latestTranscript = "";
    rec.onresult = (ev) => {
      let combined = "";
      let hasFinal = false;
      for (let i = 0; i < ev.results.length; i++) {
        const res = ev.results[i];
        combined += res[0]?.transcript ?? "";
        if (res.isFinal) hasFinal = true;
      }
      latestTranscript = combined.trim();
      setInputText(latestTranscript);
      if (hasFinal && latestTranscript) {
        setListening(false);
        void simulateQuestion(latestTranscript);
      }
    };
    rec.onerror = () => {
      setListening(false);
      setVoiceHint(
        lang === "vi"
          ? "Không thu được micro — hãy cấp quyền micro cho trình duyệt."
          : "Microphone access unavailable — check browser microphone permissions."
      );
      setTimeout(() => setVoiceHint(null), 3500);
    };
    rec.onend = () => {
      setListening(false);
    };

    recognitionRef.current = rec;
    setListening(true);
    try {
      rec.start();
    } catch {
      setListening(false);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!inputText.trim() || loading) return;
    const q = inputText;
    setInputText("");
    const answered = await simulateQuestion(q);
    if (!answered) setInputText((typed) => typed || q); // to correct
  };

  const modes: { id: "chat" | "sliders" | "chain"; label: string; icon: React.ReactNode }[] = [
    { id: "chat", label: copy.tabChat, icon: <MessageSquare className="w-3.5 h-3.5" /> },
    { id: "sliders", label: copy.tabSliders, icon: <Sliders className="w-3.5 h-3.5" /> },
    { id: "chain", label: copy.tabChain, icon: <GitBranch className="w-3.5 h-3.5" /> },
  ];

  return (
    <aside className="flex flex-col gap-5 h-full">
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <Sparkles className="w-4 h-4 text-emerald-400" />
            <h2 className="text-sm font-semibold tracking-tight text-[#F5F6F8]">
              {copy.whatIfTitle}
            </h2>
          </div>
          <p className="text-[11px] text-[#9CA3AF] mt-0.5">{copy.whatIfSubtitle}</p>
        </div>

        <div className="flex items-center gap-1 shrink-0">
          {onTogglePin && (
            <button
              type="button"
              id="toggle-pin-whatif-btn"
              onClick={onTogglePin}
              title={isPinnedSide ? "Unpin to Drawer" : "Pin Side-by-Side"}
              className={`hidden xl:inline-flex items-center gap-1 px-2.5 py-1.5 rounded-full text-[11px] transition ${
                isPinnedSide
                  ? "bg-white/[0.1] text-[#F5F6F8]"
                  : "text-[#9CA3AF] hover:text-white hover:bg-white/[0.06]"
              }`}
            >
              <PanelRight className="w-3.5 h-3.5" />
              <span>{isPinnedSide ? "Pinned" : "Pin"}</span>
            </button>
          )}
          {handleClose && (
            <button
              type="button"
              id="close-whatif-drawer-btn"
              onClick={handleClose}
              className="p-1.5 rounded-full text-[#9CA3AF] hover:text-white hover:bg-white/[0.06] transition"
              aria-label="Close What-If Drawer"
            >
              <X className="w-4 h-4" />
            </button>
          )}
        </div>
      </div>

      <div className="grid grid-cols-3 gap-1 p-1 rounded-xl bg-white/[0.03] border border-white/[0.07] text-[11px]">
        {modes.map((m) => {
          const active = tab === m.id;
          return (
            <button
              key={m.id}
              type="button"
              id={`${idPrefix}-whatif-tab-${m.id}`}
              onClick={() => setTab(m.id)}
              className={`relative z-10 py-2 px-2 rounded-lg font-medium inline-flex items-center justify-center gap-1.5 transition-colors ${
                active ? "text-[#090A0C]" : "text-[#9CA3AF] hover:text-white"
              }`}
            >
              {active && (
                <motion.span
                  layoutId={`${idPrefix}-whatif-mode-pill`}
                  transition={SPRING_SNAPPY}
                  className="absolute inset-0 -z-10 rounded-lg bg-[#F5F6F8]"
                />
              )}
              {m.icon}
              <span className="truncate">{m.label}</span>
            </button>
          );
        })}
      </div>

      <AnimatePresence mode="wait">
        {tab === "chat" && (
          <motion.div
            key="chat"
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -4 }}
            transition={{ duration: 0.18, ease: EASE_EDITORIAL }}
            className="space-y-3"
          >
            <QuickScenarioChips
              match={match}
              disabled={loading}
              onSelectQuestion={(prompt) => {
                void simulateQuestion(prompt);
              }}
            />

            <form onSubmit={(e) => void handleSubmit(e)} className="flex items-center gap-1.5">
              <button
                type="button"
                id={`${idPrefix}-whatif-voice-btn`}
                onClick={toggleVoiceInput}
                title={
                  listening
                    ? lang === "vi"
                      ? "Dừng ghi âm"
                      : "Stop voice dictation"
                    : lang === "vi"
                    ? "Nói để hỏi kịch bản What-If"
                    : "Voice-to-text What-If dictation"
                }
                className={`relative p-2.5 rounded-xl border transition shrink-0 ${
                  listening
                    ? "bg-rose-500/20 border-rose-400/50 text-rose-300"
                    : "bg-[#090A0C] border-white/[0.1] text-[#9CA3AF] hover:text-white hover:border-white/25"
                }`}
              >
                {listening ? (
                  <>
                    <span className="absolute inset-0 rounded-xl border border-rose-400/60 animate-ping" />
                    <MicOff className="w-3.5 h-3.5 relative z-10" />
                  </>
                ) : (
                  <Mic className="w-3.5 h-3.5" />
                )}
              </button>

              <input
                type="text"
                id={`${idPrefix}-whatif-chat-input`}
                value={inputText}
                onChange={(e) => setInputText(e.target.value)}
                placeholder={
                  listening
                    ? lang === "vi"
                      ? "Đang nghe... hãy nói kịch bản của bạn"
                      : "Listening... speak your What-If scenario"
                    : copy.chatPlaceholder
                }
                className="flex-1 min-w-0 rounded-xl px-3.5 py-2.5 text-xs bg-[#090A0C] border border-white/[0.1] text-[#F5F6F8] placeholder:text-[#646B78] focus:outline-none focus:border-white/30 transition"
              />
              <button
                type="submit"
                id={`${idPrefix}-whatif-chat-submit-btn`}
                disabled={loading || !inputText.trim()}
                className="px-3.5 py-2.5 rounded-xl btn-editorial-primary text-xs inline-flex items-center gap-1.5 disabled:opacity-35 shrink-0"
              >
                <Send className="w-3.5 h-3.5" />
                <span className="hidden sm:inline">{copy.askBtn}</span>
              </button>
            </form>

            {voiceHint && (
              <p className="text-[11px] text-amber-400 leading-snug">{voiceHint}</p>
            )}
            {notUnderstood && (
              <p id={`${idPrefix}-whatif-not-understood`} role="status" className="text-xs text-amber-400 leading-snug">
                {lang === "vi" ? notUnderstood.messageVi : notUnderstood.messageEn}
              </p>
            )}
          </motion.div>
        )}

        {tab === "sliders" && (
          <motion.div
            key="sliders"
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -4 }}
            transition={{ duration: 0.18, ease: EASE_EDITORIAL }}
          >
            <InteractiveScenarioSliders
              match={match}
              loading={loading}
              onSimulate={simulateSliders}
              idPrefix={idPrefix}
            />
          </motion.div>
        )}

        {tab === "chain" && (
          <motion.div
            key="chain"
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -4 }}
            transition={{ duration: 0.18, ease: EASE_EDITORIAL }}
          >
            <ChainedWhatIfBuilder match={match} idPrefix={idPrefix} />
          </motion.div>
        )}
      </AnimatePresence>

      {tab !== "chain" && (
        <div className="space-y-3 overflow-y-auto max-h-[520px] pr-0.5">
          {whatIfHistory.length === 0 ? (
            <div className="pt-3 hairline-t text-xs text-[#646B78] leading-relaxed">
              {lang === "vi" ? (
                <>
                  Gõ hoặc bấm <strong className="text-[#D1D5DB] font-medium">Micro</strong> để nói
                  câu hỏi, chỉnh thẻ đỏ / tỉ số bằng thanh trượt, hoặc chuyển sang{" "}
                  <strong className="text-[#D1D5DB] font-medium">Chuỗi kịch bản</strong> để ghép nhiều
                  biến cố liên tiếp.
                </>
              ) : (
                <>
                  Type or tap the <strong className="text-[#D1D5DB] font-medium">Mic</strong> to
                  dictate a scenario, adjust goals &amp; red cards in Sliders, or switch to{" "}
                  <strong className="text-[#D1D5DB] font-medium">Event Chain</strong> to cascade
                  multiple sequential events.
                </>
              )}
            </div>
          ) : (
            whatIfHistory.map((item, idx) => (
              <ProbabilitySwingCard
                key={`${item.question}-${idx}`}
                result={item}
                homeTeam={match.home_team}
                awayTeam={match.away_team}
                regularMinutes={match.total_minutes}
                isPinned={activeWhatIf === item}
                onPin={() =>
                  pinWhatIfToCharts(activeWhatIf === item ? null : item)
                }
              />
            ))
          )}
        </div>
      )}
    </aside>
  );
}
