"use client";

import React, { useState } from "react";
import { GitBranch, MessageSquare, Send, Sliders, Sparkles, X } from "lucide-react";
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
  onCloseMobile?: () => void;
  idPrefix?: string;
}

export function WhatIfChatWidget({
  match,
  onCloseMobile,
  idPrefix = "desktop",
}: WhatIfChatWidgetProps) {
  const lang = useMatchStore((s) => s.lang);
  const copy = t(lang);

  const {
    loading,
    activeWhatIf,
    whatIfHistory,
    simulateQuestion,
    simulateSliders,
    pinWhatIfToCharts,
  } = useWhatIfSimulator();

  const [tab, setTab] = useState<"chat" | "sliders" | "chain">("chat");
  const [inputText, setInputText] = useState("");

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!inputText.trim() || loading) return;
    const q = inputText;
    setInputText("");
    await simulateQuestion(q);
  };

  return (
    <aside className="surface-card rounded-2xl p-4 sm:p-5 flex flex-col gap-4 h-full">
      {/* Header */}
      <div className="flex items-start justify-between gap-2">
        <div className="flex items-center gap-2.5">
          <div className="w-8 h-8 rounded-xl bg-emerald-500/15 border border-emerald-500/30 flex items-center justify-center text-emerald-400 shrink-0">
            <Sparkles className="w-4 h-4" />
          </div>
          <div>
            <h2 className="text-base font-bold text-white">{copy.whatIfTitle}</h2>
            <p className="text-xs text-slate-400">{copy.whatIfSubtitle}</p>
          </div>
        </div>

        {onCloseMobile && (
          <button
            type="button"
            onClick={onCloseMobile}
            className="p-1.5 rounded-lg surface-subtle text-slate-400 hover:text-white"
            aria-label="Close What-If Drawer"
          >
            <X className="w-4 h-4" />
          </button>
        )}
      </div>

      {/* 3-Mode Switcher: AI Chat / Sliders / Multi-Step Event Chain */}
      <div className="grid grid-cols-3 gap-1 p-1 rounded-xl surface-subtle text-[11px]">
        <button
          type="button"
          id={`${idPrefix}-whatif-tab-chat`}
          onClick={() => setTab("chat")}
          className={`py-2 px-2 rounded-lg font-semibold inline-flex items-center justify-center gap-1 transition ${
            tab === "chat"
              ? "bg-slate-800 text-white shadow-sm"
              : "text-slate-400 hover:text-white"
          }`}
        >
          <MessageSquare className="w-3.5 h-3.5 shrink-0" />
          <span className="truncate">{copy.tabChat}</span>
        </button>
        <button
          type="button"
          id={`${idPrefix}-whatif-tab-sliders`}
          onClick={() => setTab("sliders")}
          className={`py-2 px-2 rounded-lg font-semibold inline-flex items-center justify-center gap-1 transition ${
            tab === "sliders"
              ? "bg-slate-800 text-white shadow-sm"
              : "text-slate-400 hover:text-white"
          }`}
        >
          <Sliders className="w-3.5 h-3.5 shrink-0" />
          <span className="truncate">{copy.tabSliders}</span>
        </button>
        <button
          type="button"
          id={`${idPrefix}-whatif-tab-chain`}
          onClick={() => setTab("chain")}
          className={`py-2 px-2 rounded-lg font-semibold inline-flex items-center justify-center gap-1 transition ${
            tab === "chain"
              ? "bg-slate-800 text-white shadow-sm"
              : "text-slate-400 hover:text-white"
          }`}
        >
          <GitBranch className="w-3.5 h-3.5 shrink-0" />
          <span className="truncate">{copy.tabChain}</span>
        </button>
      </div>

      {tab === "chat" && (
        <>
          <QuickScenarioChips
            match={match}
            disabled={loading}
            onSelectQuestion={(prompt) => {
              void simulateQuestion(prompt);
            }}
          />

          <form onSubmit={(e) => void handleSubmit(e)} className="flex gap-2">
            <input
              type="text"
              id={`${idPrefix}-whatif-chat-input`}
              value={inputText}
              onChange={(e) => setInputText(e.target.value)}
              placeholder={copy.chatPlaceholder}
              className="flex-1 min-w-0 rounded-xl px-3.5 py-2.5 text-xs bg-slate-950/90 border border-slate-800 text-white placeholder:text-slate-500 focus:outline-none focus:border-emerald-500/60"
            />
            <button
              type="submit"
              id={`${idPrefix}-whatif-chat-submit-btn`}
              disabled={loading || !inputText.trim()}
              className="px-3.5 py-2.5 rounded-xl bg-emerald-500 text-slate-950 font-bold text-xs inline-flex items-center gap-1.5 hover:bg-emerald-400 transition disabled:opacity-40 shrink-0"
            >
              <Send className="w-3.5 h-3.5" />
              <span>{copy.askBtn}</span>
            </button>
          </form>
        </>
      )}

      {tab === "sliders" && (
        <InteractiveScenarioSliders
          match={match}
          loading={loading}
          onSimulate={simulateSliders}
          idPrefix={idPrefix}
        />
      )}

      {tab === "chain" && (
        <ChainedWhatIfBuilder match={match} idPrefix={idPrefix} />
      )}

      {/* Results Stream for Chat / Sliders */}
      {tab !== "chain" && (
        <div className="space-y-3 overflow-y-auto max-h-[500px] pr-0.5">
          {whatIfHistory.length === 0 ? (
            <div className="rounded-xl p-4 surface-subtle text-xs text-slate-400 leading-relaxed">
              {lang === "vi" ? (
                <>
                  Chọn nhanh gợi ý, nhập câu hỏi hoặc chuyển sang tab{" "}
                  <strong className="text-slate-200">Chuỗi Kịch Bản</strong> để ghép nhiều
                  biến cố liên tiếp (VD: gỡ hòa phút 65&apos; → thẻ đỏ phút 72&apos;).
                </>
              ) : (
                <>
                  Tap a quick chip, ask any question, or switch to{" "}
                  <strong className="text-slate-200">Event Chain</strong> to cascade
                  multiple sequential future events onto the Ghost Ribbon.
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
