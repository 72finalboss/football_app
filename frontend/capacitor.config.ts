import type { CapacitorConfig } from "@capacitor/cli";

const config: CapacitorConfig = {
  appId: "com.finalboss72.footballprob",
  appName: "LiveProb Football",
  webDir: "out",
  server: {
    androidScheme: "https",
    iosScheme: "capacitor",
  },
  ios: {
    contentInset: "automatic",
    backgroundColor: "#090A0C",
    allowsLinkPreview: false,
    preferredContentMode: "mobile",
    scrollEnabled: true,
  },
};

export default config;
