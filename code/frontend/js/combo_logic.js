// Where a combo stands between its levels. No screen code here, so it can be tested.
export const NEAR_SHARE = 0.3;      // warn when less than this much of the stoploss amount is left

export const near = (pnl, stoploss) => pnl != null && stoploss != null
  && pnl - stoploss < NEAR_SHARE * Math.abs(stoploss);

// The bar of a combo. The black line (zero) is always in the middle. A loss fills the left half in red,
// a gain fills the right half in green. A half is full when its level is reached: the left half is the
// stoploss, the right half the target. A level that is off borrows the size of the other one.
// Returns { side: "left" | "right" | null, share: 0 to 100 of that half }, or null when no bar makes
// sense: both levels off, or a level on the wrong side of zero (a profit already locked in).
export function bar(pnl, { stoploss, target }) {
  if ((stoploss ?? -1) > 0 || (target ?? 1) < 0) return null;
  const left = stoploss != null ? -stoploss : target, right = target != null ? target : -stoploss;
  if (left == null || right == null) return null;
  const value = pnl ?? 0, size = value < 0 ? left : right;
  const share = value === 0 ? 0 : size > 0 ? Math.min(100, Math.abs(value) / size * 100) : 100;
  return { side: value < 0 ? "left" : value > 0 ? "right" : null, share };
}

// What the levels on a combo's row look like: "locked" (saved and being watched: press Edit),
// "editing" (boxes open: Apply or Cancel) or "open" (nothing saved yet, or not watching: just Apply).
const WATCHED = ["watching", "counting", "waiting for prices", "market closed"];
export const rowMode = (status, { stoploss, target }, editing) => editing ? "editing"
  : WATCHED.includes(status) && (stoploss != null || target != null) ? "locked" : "open";

// What the Cancel button does: "restore" (put the saved levels back), "remove" (no levels saved:
// take the combo away, the legs go back to My Positions) or null (no Cancel button).
const NO_CANCEL = ["closed", "exiting", "exit incomplete", "order waiting"];
export const cancelDoes = (status, { stoploss, target }, editing) => editing ? "restore"
  : stoploss == null && target == null && !NO_CANCEL.includes(status) ? "remove" : null;

// The Remove button (take away a combo that has levels) appears only after pressing Edit.
export const canRemove = (status, editing) => editing && !NO_CANCEL.includes(status);

// Has the P&L already reached this level?
export const passed = (pnl, level, kind) => kind === "stoploss" ? pnl <= level : pnl >= level;
