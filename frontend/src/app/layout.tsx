import type { Metadata, Viewport } from "next";
import localFont from "next/font/local";
import { PreferencesLoader } from "@/components/PreferencesLoader";
import { MotionProvider } from "@/components/motion/MotionPrimitives";
import "./globals.css";

// Bundled in the repo (see fonts/README.md): fetching them from Google Fonts at build time failed phone builds.
// The family names stay the real ones because charts and the match-card canvas name them directly.
const plusJakartaSans = localFont({
  src: "./fonts/PlusJakartaSans-wght.woff2",
  weight: "200 800",
  variable: "--font-sans",
  display: "swap",
  declarations: [{ prop: "font-family", value: "Plus Jakarta Sans" }],
});

const jetbrainsMono = localFont({
  src: "./fonts/JetBrainsMono-wght.woff2",
  weight: "400 800",
  variable: "--font-mono",
  display: "swap",
  declarations: [{ prop: "font-family", value: "JetBrains Mono" }],
});

export const metadata: Metadata = {
  title: "LiveProb — Editorial Football Probability & Tactical Telemetry",
  description:
    "StatsBomb-calibrated live football exact scoreline forecast, win-probability trajectory, real squad substitution modeling, and counterfactual What-If simulator.",
  manifest: "/manifest.json",
  icons: {
    icon: [
      { url: "/icons/icon-192.png", sizes: "192x192", type: "image/png" },
      { url: "/icons/icon-512.png", sizes: "512x512", type: "image/png" },
    ],
    apple: [{ url: "/icons/apple-touch-icon.png", sizes: "180x180", type: "image/png" }],
  },
  appleWebApp: {
    capable: true,
    statusBarStyle: "black-translucent",
    title: "LiveProb",
  },
};

export const viewport: Viewport = {
  themeColor: "#090A0C",
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="vi" className={`${plusJakartaSans.variable} ${jetbrainsMono.variable}`}>
      <body className="font-sans min-h-screen bg-[#090A0C] text-[#F5F6F8] selection:bg-emerald-500/25 selection:text-white">
        <PreferencesLoader />
        <MotionProvider>{children}</MotionProvider>
      </body>
    </html>
  );
}
