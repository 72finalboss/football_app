"use client";

import React, { useMemo } from "react";
import { motion } from "framer-motion";
import { SPRING_SNAPPY } from "@/components/motion/MotionPrimitives";
import { useMatchStore } from "@/store/useMatchStore";
import type { MatchSummary } from "@/types/match";

interface QuickScenarioChipsProps {
  match: MatchSummary;
  disabled?: boolean;
  onSelectQuestion: (question: string) => void;
}

export function QuickScenarioChips({
  match,
  disabled,
  onSelectQuestion,
}: QuickScenarioChipsProps) {
  const lang = useMatchStore((s) => s.lang);
  const { home_goals: hG, away_goals: aG } = match.state;
  const maxMin = match.total_minutes + match.added_time;
  const plus5 = Math.min(maxMin, Math.round(match.current_minute + 5));
  const plus15 = Math.min(maxMin, Math.round(match.current_minute + 15));
  const target80 = Math.min(maxMin, Math.max(Math.round(match.current_minute + 8), 80));

  const chips = useMemo(() => {
    if (lang === "vi") {
      const list: { label: string; prompt: string }[] = [];
      if (hG > aG) {
        list.push({
          label: `${match.away_short} gỡ hòa phút ${plus5}'`,
          prompt: `Nếu ${match.away_team} gỡ hòa ở phút ${plus5} thì cán cân đảo chiều bao nhiêu %?`,
        });
        list.push({
          label: `Giữ ${hG}–${aG} đến ${plus15}'`,
          prompt: `Nếu giữ nguyên tỉ số ${hG}-${aG} này đến phút ${plus15} thì xác suất thắng tăng lên bao nhiêu %?`,
        });
      } else if (aG > hG) {
        list.push({
          label: `${match.home_short} gỡ hòa phút ${plus5}'`,
          prompt: `Nếu ${match.home_team} gỡ hòa ở phút ${plus5} thì cán cân đảo chiều bao nhiêu %?`,
        });
        list.push({
          label: `Giữ ${hG}–${aG} đến ${plus15}'`,
          prompt: `Nếu giữ nguyên tỉ số ${hG}-${aG} đến phút ${plus15} thì sao?`,
        });
      } else {
        list.push({
          label: `${match.home_short} mở tỉ số phút ${plus5}'`,
          prompt: `Nếu ${match.home_team} ghi thêm 1 bàn ở phút ${plus5} thì xác suất thắng là bao nhiêu %?`,
        });
        list.push({
          label: `Hòa ${hG}–${aG} đến ${plus15}'`,
          prompt: `Nếu giữ nguyên tỉ số ${hG}-${aG} đến phút ${plus15} thì cửa Hòa lên bao nhiêu %?`,
        });
      }
      list.push({
        label: `${match.home_short} thẻ đỏ phút ${plus5}'`,
        prompt: `Nếu ${match.home_team} bị thẻ đỏ ở phút ${plus5} thì nguy cơ mất điểm là bao nhiêu %?`,
      });
      list.push({
        label: `Mấy bàn trước ${target80}' để >95%?`,
        prompt: `Cần ghi thêm mấy bàn trước phút ${target80} để chắc chắn thắng trên 95%?`,
      });
      return list;
    }

    const enList: { label: string; prompt: string }[] = [];
    if (hG > aG) {
      enList.push({
        label: `${match.away_short} equalize at ${plus5}'`,
        prompt: `What if ${match.away_team} equalize at minute ${plus5}?`,
      });
      enList.push({
        label: `Hold ${hG}–${aG} until ${plus15}'`,
        prompt: `What if the ${hG}-${aG} score holds until minute ${plus15}?`,
      });
    } else if (aG > hG) {
      enList.push({
        label: `${match.home_short} equalize at ${plus5}'`,
        prompt: `What if ${match.home_team} equalize at minute ${plus5}?`,
      });
      enList.push({
        label: `Hold ${hG}–${aG} until ${plus15}'`,
        prompt: `What if the ${hG}-${aG} score holds until minute ${plus15}?`,
      });
    } else {
      enList.push({
        label: `${match.home_short} score at ${plus5}'`,
        prompt: `What if ${match.home_team} score a goal at minute ${plus5}?`,
      });
      enList.push({
        label: `Stay ${hG}–${aG} until ${plus15}'`,
        prompt: `What if the ${hG}-${aG} score holds until minute ${plus15}?`,
      });
    }
    enList.push({
      label: `${match.home_short} red card at ${plus5}'`,
      prompt: `What if ${match.home_team} get a red card at minute ${plus5}?`,
    });
    enList.push({
      label: `Goals by ${target80}' for >95%?`,
      prompt: `How many more goals needed before minute ${target80} to exceed 95% win probability?`,
    });
    return enList;
  }, [
    lang,
    hG,
    aG,
    plus5,
    plus15,
    target80,
    match.home_short,
    match.away_short,
    match.home_team,
    match.away_team,
  ]);

  return (
    <div className="flex flex-wrap gap-1.5">
      {chips.map((chip) => (
        <motion.button
          key={chip.label}
          type="button"
          disabled={disabled}
          whileHover={{ y: -1 }}
          whileTap={{ scale: 0.97 }}
          transition={SPRING_SNAPPY}
          onClick={() => onSelectQuestion(chip.prompt)}
          className="px-3 py-1.5 rounded-full text-[11px] btn-editorial-ghost text-[#D1D5DB] disabled:opacity-45 text-left"
        >
          {chip.label}
        </motion.button>
      ))}
    </div>
  );
}
