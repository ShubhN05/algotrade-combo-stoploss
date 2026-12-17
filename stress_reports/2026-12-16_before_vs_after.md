# Stress test: before and after the three fixes (2026-12-16)

| Test | Before | After |
|---|---|---|
| 8 combos exit together, a 9th crosses 3 s later (real waiting): the 9th combo's order went out this many seconds after its price crossed | 23.1 (FAIL) | 0.8 (PASS) |
| 8 combos exit together, a 9th crosses 3 s later (real waiting): slowest answer of the screen data (ms) | 9808 (FAIL) | 1362 (PASS) |
| 8 combos exit together, a 9th crosses 3 s later (real waiting): total seconds | 28.0 (FAIL) | 16.3 (PASS) |
| 50 combos exit together: last order after (s) | 232.0 (NOTE) | 26.1 (NOTE) |
| 20 combos of 2 legs exit together: last order after (s) | 65.7 (PASS) | 16.4 (PASS) |
| Live prices: price move to first order (s): seconds from price move to the order | 0.9 (NOTE) | 0.6 (PASS) |
| Live prices: price move to first order (s): Zerodha reads before the first order | 4 (NOTE) | 2 (PASS) |
| Backup prices: price move to first order (s): seconds from price move to the order | 1.7 (NOTE) | 1.4 (PASS) |
| Backup prices: price move to first order (s): Zerodha reads before the first order | 4 (NOTE) | 2 (PASS) |
| A price of 0 on a bought option: exit sent on a zero price | True (FAIL) | False (PASS) |
| 200 random chaos runs: runs that broke a rule | 3 (FAIL) | 0 (PASS) |

Totals before: {'PASS': 61, 'NOTE': 10, 'FAIL': 3, 'ERROR': 0}
Totals after: {'PASS': 66, 'NOTE': 8, 'FAIL': 0, 'ERROR': 0}

Note on the first row: the "before" report measured 23.1 s with a mistake in the test itself (the price feed was pushing the old price at the same time, so the moment the rules saw the new price was partly random). Re-measured correctly on the old code the same test gave 17.2 s, with the first 8 orders spread from 0.7 s to 18.4 s and the screen blocked for 9.0 s. The "after" numbers are from the corrected test.

"NOTE" rows that remain are limits to know, not failures: a price spike shorter than one backup request is not seen, a big exit can end partly done if Zerodha refuses slices, the daily limit stops exits beyond it, and 50 combos exiting at once still need about 26 s for the last order because every request to Zerodha waits 0.15 s.
