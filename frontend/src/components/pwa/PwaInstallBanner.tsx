"use client";

import React, { useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { Download, ExternalLink, Smartphone } from "lucide-react";
import { EASE_EDITORIAL } from "@/components/motion/MotionPrimitives";
import { t } from "@/lib/i18n";
import { useMatchStore } from "@/store/useMatchStore";

interface BeforeInstallPromptEvent extends Event {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: "accepted" | "dismissed" }>;
}

/** The newest build of main, put there by .github/workflows/build-apk.yml. */
export const ANDROID_APK_URL =
  "https://github.com/72finalboss/football_app/releases/download/android-latest/football-live-prob.apk";

const IOS_IPA_WORKFLOW_URL =
  "https://github.com/72finalboss/football_app/actions/workflows/build-ios.yml";

interface PwaInstallBannerProps {
  compact?: boolean;
}

export function PwaInstallBanner({ compact = false }: PwaInstallBannerProps) {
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
    <div className="space-y-2.5">
      <div className={`flex flex-wrap items-center gap-2 text-xs ${compact ? "flex-col items-stretch" : ""}`}>
        <a
          href={ANDROID_APK_URL}
          id="download-android-apk-btn"
          className="inline-flex items-center justify-between gap-2 px-3 py-2 rounded-lg btn-editorial-ghost text-[#E5E7EB] font-medium"
        >
          <span className="inline-flex items-center gap-2">
            <Download className="w-3.5 h-3.5 text-emerald-400" />
            <span>{copy.downloadApkBtn}</span>
          </span>
          <span className="font-mono text-[10px] text-[#646B78]">APK</span>
        </a>

        <button
          type="button"
          id="install-ios-app-btn"
          onClick={() => setInstallPanel((prev) => (prev === "ios" ? "none" : "ios"))}
          className="inline-flex items-center justify-between gap-2 px-3 py-2 rounded-lg btn-editorial-ghost text-[#E5E7EB] font-medium"
        >
          <span className="inline-flex items-center gap-2">
            <Smartphone className="w-3.5 h-3.5 text-[#9CA3AF]" />
            <span>{copy.downloadIosBtn}</span>
          </span>
          <span className="font-mono text-[10px] text-[#646B78]">IPA</span>
        </button>

        <button
          type="button"
          id="install-pwa-btn"
          onClick={() => void handleInstallClick()}
          className="inline-flex items-center justify-between gap-2 px-3 py-2 rounded-lg btn-editorial-ghost text-[#E5E7EB] font-medium"
        >
          <span className="inline-flex items-center gap-2">
            <Smartphone className="w-3.5 h-3.5 text-[#9CA3AF]" />
            <span>{copy.installPwaBtn}</span>
          </span>
          <span className="font-mono text-[10px] text-[#646B78]">PWA</span>
        </button>
      </div>

      <AnimatePresence initial={false}>
        {installPanel === "ios" && (
          <motion.div
            key="ios-guide"
            id="ios-install-guide-panel"
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: "auto" }}
            exit={{ opacity: 0, height: 0 }}
            transition={{ duration: 0.24, ease: EASE_EDITORIAL }}
            className="overflow-hidden"
          >
            <div className="rounded-xl p-3.5 surface-subtle text-xs text-[#9CA3AF] space-y-2">
              <div className="font-semibold text-[#F5F6F8]">
                {lang === "vi"
                  ? "Cài đặt LiveProb trên iPhone / iPad"
                  : "Install LiveProb on iPhone / iPad"}
              </div>
              <div className="space-y-1.5 leading-relaxed">
                <p>
                  <strong className="text-[#F5F6F8]">
                    1. Native iOS .IPA:{" "}
                  </strong>
                  {lang === "vi"
                    ? "Tải LiveProb-Football-iOS-unsigned.ipa từ GitHub Actions rồi ký & cài qua AltStore, SideStore, Sideloadly hoặc mở Xcode."
                    : "Download LiveProb-Football-iOS-unsigned.ipa from GitHub Actions and sideload via AltStore, SideStore, Sideloadly, or Xcode."}
                </p>
                <p>
                  <strong className="text-[#F5F6F8]">
                    2. Safari PWA:{" "}
                  </strong>
                  {lang === "vi"
                    ? "Mở bằng Safari → Chia sẻ → Thêm vào màn hình chính để chạy toàn màn hình."
                    : "Open in Safari → Share → Add to Home Screen for full-screen standalone mode."}
                </p>
              </div>
              <a
                href={IOS_IPA_WORKFLOW_URL}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1.5 text-[11px] font-semibold text-emerald-400 hover:text-emerald-300 transition"
              >
                <ExternalLink className="w-3 h-3" />
                <span>
                  {lang === "vi" ? "Mở bản build iOS (.IPA) trên GitHub Actions" : "Open iOS (.IPA) Builds on GitHub Actions"}
                </span>
              </a>
            </div>
          </motion.div>
        )}

        {installPanel === "pwa" && (
          <motion.div
            key="pwa-guide"
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: "auto" }}
            exit={{ opacity: 0, height: 0 }}
            transition={{ duration: 0.22, ease: EASE_EDITORIAL }}
            className="overflow-hidden"
          >
            <div className="rounded-xl p-3 surface-subtle text-xs text-[#9CA3AF] leading-relaxed">
              {lang === "vi"
                ? "Trên Chrome Android chọn Menu ⋮ → Cài đặt ứng dụng; trên Safari iOS bấm Chia sẻ → Thêm vào màn hình chính."
                : "On Android Chrome tap Menu ⋮ → Install app; on iOS Safari tap Share → Add to Home Screen."}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
