"use client";

import React, { useEffect, useState } from "react";
import { Download, Smartphone } from "lucide-react";
import { t } from "@/lib/i18n";
import { useMatchStore } from "@/store/useMatchStore";

interface BeforeInstallPromptEvent extends Event {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: "accepted" | "dismissed" }>;
}

export function PwaInstallBanner() {
  const lang = useMatchStore((s) => s.lang);
  const copy = t(lang);

  const [deferredPrompt, setDeferredPrompt] =
    useState<BeforeInstallPromptEvent | null>(null);
  const [iosHintOpen, setIosHintOpen] = useState(false);

  useEffect(() => {
    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("/sw.js").catch(() => {
        // ignore sw registration errors in dev
      });
    }

    const handler = (e: Event) => {
      e.preventDefault();
      setDeferredPrompt(e as BeforeInstallPromptEvent);
    };
    window.addEventListener("beforeinstallprompt", handler);
    return () => window.removeEventListener("beforeinstallprompt", handler);
  }, []);

  const handleInstallClick = async () => {
    if (deferredPrompt) {
      await deferredPrompt.prompt();
      setDeferredPrompt(null);
    } else {
      setIosHintOpen((prev) => !prev);
    }
  };

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <a
          href="/downloads/football-live-prob.apk"
          download="football-live-prob.apk"
          id="download-android-apk-btn"
          className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-emerald-500/15 border border-emerald-500/35 text-emerald-300 hover:bg-emerald-500/25 font-semibold transition"
        >
          <Download className="w-3.5 h-3.5" />
          <span>{copy.downloadApkBtn}</span>
        </a>

        <button
          type="button"
          id="install-pwa-btn"
          onClick={() => void handleInstallClick()}
          className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl surface-subtle text-slate-200 hover:text-white font-semibold transition"
        >
          <Smartphone className="w-3.5 h-3.5 text-emerald-400" />
          <span>{copy.installPwaBtn}</span>
        </button>
      </div>

      {iosHintOpen && (
        <div className="rounded-xl p-3 surface-subtle text-xs text-slate-300">
          {lang === "vi"
            ? "📲 Để cài nhanh như App gốc: Trên Chrome Android chọn Menu ⋮ → 'Cài đặt ứng dụng'; trên Safari iOS bấm Chia sẻ (Share) → 'Thêm vào MH chính' (Add to Home Screen)."
            : "📲 To install as a standalone app: On Android Chrome tap Menu ⋮ → 'Install app'; on iOS Safari tap Share → 'Add to Home Screen'."}
        </div>
      )}
    </div>
  );
}
