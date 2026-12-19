// Python's rounding and number formatting, so the offline engine's numbers and texts match the backend's exactly.

/** Python's round(x, digits): round half to even on the exact binary value (toFixed rounds exact ties away from 0). */
export function pyRound(x: number, digits = 0): number {
  const r = Number(x.toFixed(digits));
  const scaled = Math.abs(x) * 10 ** digits;
  if (Math.abs(scaled - Math.floor(scaled) - 0.5) > 1e-6) return r;
  const exact = Math.abs(x).toFixed(digits + 25);
  if (exact.slice(-25) !== "5" + "0".repeat(24)) return r;
  const kept = exact.slice(0, -25).replace(/\.$/, "");
  if (Number(kept[kept.length - 1]) % 2 === 1) return r;
  return x < 0 ? -Number(kept) : Number(kept);
}

/** Python's f"{x:.{digits}f}" (which keeps the sign of a negative value that rounds to zero: "-0.0"). */
export function pyFixed(x: number, digits: number): string {
  const s = pyRound(Math.abs(x), digits).toFixed(digits);
  return x < 0 || Object.is(x, -0) ? `-${s}` : s;
}

/** Python's f"{x:+.{digits}f}": always signed. */
export function pySigned(x: number, digits: number): string {
  const s = pyFixed(x, digits);
  return s.startsWith("-") ? s : `+${s}`;
}

/** Python's max(items, key=key): the first item with the largest key (undefined for no items). */
export function firstMax<T>(items: readonly T[], key: (item: T) => number): T | undefined {
  let best: T | undefined;
  let bestKey = -Infinity;
  for (const it of items) {
    const k = key(it);
    if (best === undefined || k > bestKey) {
      best = it;
      bestKey = k;
    }
  }
  return best;
}

/**
 * Python's sum() over floats (3.12+): Neumaier-compensated. Liverpool's six shots by 52' of the 2005 final
 * (0.0315 + 0.0346 + 0.0463 + 0.0376 + 0.0791 + 0.0059) sum to 0.23500000000000001 there, shown as "0.24", where a
 * plain running total gives the double just below 0.235, shown as "0.23". Use it where the backend calls sum() on
 * Python floats; a sum over numpy elements, or a running `+=`, is a plain left-to-right addition there too.
 */
export function pySum(xs: Iterable<number>): number {
  let f = 0;
  let c = 0;
  for (const x of xs) {
    const t = f + x;
    if (Math.abs(f) >= Math.abs(x)) c += f - t + x;
    else c += x - t + f;
    f = t;
  }
  return c !== 0 && Number.isFinite(c) ? f + c : f;
}
