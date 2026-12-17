// The open profit or loss of the ticked legs: what a combo made from them would start with.
// Null when any of them has no price, because a part of the total would mislead.
export function selectedPnl(legs, ticked) {
  const open = new Map(legs.map((leg) => [leg.key, leg.pnl]));
  let sum = 0;
  for (const key of ticked) {
    const pnl = open.get(key);
    if (pnl == null) return null;
    sum += pnl;
  }
  return sum;
}
