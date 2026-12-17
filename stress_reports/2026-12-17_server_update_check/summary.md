# AlgoTrade stress test, 2026-12-16 11:49

74 scenarios in 457 s on a pretend Zerodha. PASS 66, NOTE 8, FAIL 0, ERROR 0.

1. **NOTE**: The position grows during the exit (you sell more on Zerodha). 65 extra units you added stay open and the website does not mention them (status 'exit incomplete')
   - Why it matters: If you sell more on Zerodha during an exit, the website only closes what it was protecting. The extra stays open. That is safe (it never flips the position) but it should be mentioned.
   - Suggested fix: At the end of an exit, if a leg still shows a position, say 'X units are still open on Zerodha' in the popup.
2. **NOTE**: The market closes in the middle of the exit. status after the close: exit incomplete, 3 order(s)
   - Why it matters: An exit that is still not finished when the market closes ends as 'exit incomplete'. That is correct. It is here so you know that no order is sent after the close.
   - Suggested fix: Nothing to change.
3. **NOTE**: Every second slice is refused. 10 lots stayed open, status 'exit incomplete'
   - Why it matters: If Zerodha refuses some slices of a big exit, the rest closes, the refused part is tried again, and after 3 tries the website stops with part of the position still open. You are told, and you must finish it by hand.
   - Suggested fix: Nothing to fix in the website. Be aware that a big exit can end partly done.
4. **NOTE**: More slices than Zerodha allows (assumed maximum 3). 250 lots stay open, status 'exit incomplete': if Zerodha limits the number of slices the website cannot close an exit this big. Close it on Zerodha in parts.
   - Why it matters: If Zerodha limits how many slices one slicing request may have (this test assumes 3, the real number is not known), a very large exit is refused 3 times and left to you.
   - Suggested fix: Test the biggest exit you plan with 1 or 2 real lots first to learn the freeze limit, and ask Zerodha how many slices one request may have. If it is limited, the website can send a very large exit in several slicing requests.
5. **NOTE**: A price spike that lasts less than a second, on backup prices. a spike shorter than one backup request is not seen. Known limit of backup prices (about 1 s).
   - Why it matters: On backup prices (one request a second) a price move shorter than the gap between two requests is not seen. On live WebSocket prices it is seen.
   - Suggested fix: Known limit of backup prices. The faster backup start (1 second) and the 5-second WebSocket reconnect keep this window short.
6. **NOTE**: The same with the default daily limit of 20. with the limit at 20, 10 of 20 combos were NOT exited. They show 'exit incomplete' and a popup.
   - Why it matters: With the limit at 20, only 20 legs can be exited a day. In a bad day with 20 combos of 2 legs, 10 combos are not exited, and the website only tells you.
   - Suggested fix: Choose the limit with your real maximum in mind (a limit is only a guard against a bug). Unlimited is available on the Settings page.
7. **NOTE**: 50 combos of 1 leg hit the stoploss together. the last of 50 exits was sent 26.1 s after the price crossed the level, because every request waits its turn (0.15 s each)
   - Why it matters: Exits run one after another, and each one makes about 14 requests of 0.15 s. The 50th exit is sent minutes late. You have fewer combos, but 10 combos still means the last one waits about 35 seconds.
   - Suggested fix: Same as the real-time finding: one shared read per loop, first orders for all combos first, clean-up after.
8. **NOTE**: 40 wrong-password logins at once, then the right one. right after the attack the owner is locked out too (same address). It is a safe default, but an attacker who knows your username can keep you out for as long as they keep trying.
   - Why it matters: After 5 wrong tries from one address the login is locked for 5 minutes, which also locks you out if someone hammers your username from the same address. This is a safe default.
   - Suggested fix: Nothing to change now. Later: lock per address and username, so you can still log in from your own address.
