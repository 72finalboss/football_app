"use client";

import React, { useEffect, useState } from "react";
import { Download, ExternalLink, Smartphone } from "lucide-react";
import { t } from "@/lib/i18n";
import { useMatchStore } from "@/store/useMatchStore";

interface BeforeInstallPromptEvent extends Event {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: "accepted" | "dismissed" }>;
}

const IOS_IPA_WORKFLOW_URL =
  "https://github.com/72finalboss/football_app/actions/workflows/build-ios.yml";

export function PwaInstallBanner() {
  const lang = useMatchStore((s) => s.lang);
  const copy = t(lang);

  const [deferredPrompt, setDeferredPrompt] =
    useState<BeforeInstallPromptEvent | null>(null);
  const [installPanel, setInstallPanel] = useState<"none" | "pwa" | "ios">("none");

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
      setInstallPanel((prev) => (prev === "pwa" ? "none" : "pwa"));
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
          id="install-ios-app-btn"
          onClick={() => setInstallPanel((prev) => (prev === "ios" ? "none" : "ios"))}
          className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-sky-500/15 border border-sky-500/35 text-sky-300 hover:bg-sky-500/25 font-semibold transition"
        >
          <Smartphone className="w-3.5 h-3.5" />
          <span>{copy.downloadIosBtn}</span>
        </button>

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

      {installPanel === "ios" && (
        <div
          id="ios-install-guide-panel"
          className="rounded-xl p-3.5 surface-subtle border border-sky-500/30 text-xs text-slate-300 space-y-2"
        >
          <div className="font-semibold text-sky-300">
            {lang === "vi"
              ? "🍎 Cài đặt LiveProb Pro trên iPhone / iPad (2 cách):"
              : "🍎 Install LiveProb Pro on iPhone / iPad (2 options):"}
          </div>
          <div className="space-y-1.5 text-slate-300 leading-relaxed">
            <p>
              <strong className="text-white">
                {lang === "vi" ? "1. Cài file .IPA gốc (AltStore / Sideloadly / Xcode): " : "1. Native iOS .IPA (AltStore / Sideloadly / Xcode): "}
              </strong>
              {lang === "vi" ? (
                <>
                  Tải artifact <code className="px-1 py-0.5 rounded bg-slate-900 text-sky-200 font-mono text-[11px]">LiveProb-Football-iOS-unsigned.ipa</code> từ GitHub Actions macOS build, rồi ký &amp; cài qua AltStore, SideStore, Sideloadly hoặc mở <code className="px-1 py-0.5 rounded bg-slate-900 text-sky-200 font-mono text-[11px]">frontend/ios/App/App.xcodeproj</code> trong Xcode.
                </>
              ) : (
                <>
                  Download <code className="px-1 py-0.5 rounded bg-slate-900 text-sky-200 font-mono text-[11px]">LiveProb-Football-iOS-unsigned.ipa</code> from the macOS GitHub Actions build and sideload via AltStore, SideStore, or Sideloadly — or open <code className="px-1 py-0.5 rounded bg-slate-900 text-sky-200 font-mono text-[11px]">frontend/ios/App/App.xcodeproj</code> in Xcode.
                </>
              )}
            </p>
            <p>
              <strong className="text-white">
                {lang === "vi" ? "2. Cài nhanh không cần máy Mac (Safari PWA): " : "2. Instant Install — No Mac Needed (Safari PWA): "}
              </strong>
              {lang === "vi"
                ? "Mở bằng Safari → bấm nút Chia sẻ (Share) → chọn \"Thêm vào MH chính\" (Add to Home Screen) để chạy toàn màn hình & dùng offline."
                : "Open in Safari → tap Share → select \"Add to Home Screen\" for full-screen standalone mode with offline engine."}
            </p>
          </div>
          <a
            href={IOS_IPA_WORKFLOW_URL}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-sky-500/20 border border-sky-500/40 text-sky-200 hover:bg-sky-500/30 font-semibold transition"
          >
            <ExternalLink className="w-3.5 h-3.5" />
            <span>
              {lang === "vi" ? "Mở Bản Build iOS (.IPA) trên GitHub Actions" : "Open iOS (.IPA) Builds on GitHub Actions"}
            </span>
          </a>
        </div>
      )}

      {installPanel === "pwa" && (
        <div className="rounded-xl p-3 surface-subtle text-xs text-slate-300">
          {lang === "vi"
            ? "📲 Để cài nhanh như App gốc: Trên Chrome Android chọn Menu ⋮ → 'Cài đặt ứng dụng'; trên Safari iOS bấm Chia sẻ (Share) → 'Thêm vào MH chính' (Add to Home Screen)."
            : "📲 To install as a standalone app: On Android Chrome tap Menu ⋮ → 'Install app'; on iOS Safari tap Share → 'Add to Home Screen'."}
        </div>
      )}
    </div>
  );
}
