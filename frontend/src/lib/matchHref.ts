// The static export prerenders a page for each bundled replay; every other match opens through /match/custom?id=.
const PRERENDERED_MATCH_IDS = new Set(["sb-3943043", "sb-3942226", "sb-3869685", "sb-2302764", "sb-18245"]);

export function matchHref(matchId: string): string {
  return PRERENDERED_MATCH_IDS.has(matchId) ? `/match/${matchId}` : `/match/custom?id=${encodeURIComponent(matchId)}`;
}
