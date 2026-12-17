# AlgoTrade stress test, 2026-12-16 10:08

74 scenarios in 252 s on a pretend Zerodha. PASS 61, NOTE 10, FAIL 3, ERROR 0.

1. **FAIL**: A price of zero arrives for a bought leg. a price of 0 on a bought option fired the stoploss and sold the leg
   - Why it matters: A price of 0 (an option that has not traded yet, or a broken tick) is believed. For a bought option it looks like a total loss, so the stoploss fires and the website SELLS the option for real.
   - Suggested fix: Ignore a price of 0 (or a price that jumped more than, say, 50% in one tick without a trade) and keep the last good price. Tell you if prices stay bad for a few seconds.
2. **FAIL**: 8 combos hit the stoploss together and a 9th does 3 s later (REAL waiting, about 30 s). a watching combo's stoploss waited 23.1 s because other exits were running (rules loop busy) | the screen data was blocked for 9808 ms while exits ran (it needs the same lock)
   - Why it matters: While one exit waits for Zerodha, the website holds its main lock. Other combos are not checked, and the screen cannot get its data, until that exit's turn is over. In a fast market, when many combos hit together, a combo that crosses its stoploss a few seconds later can wait about 20 seconds, and the screen freezes for about 10 seconds. After 15 seconds of silence the screen shows 'the website has stopped answering'.
   - Suggested fix: Read positions and orders from Zerodha once per loop and share the answer between all combos. Send the first exit order of every combo before doing any clean-up reads. Never wait for Zerodha while holding the lock that the screen and the rules need.
3. **FAIL**: Random chaos. 2 run(s): still 'exiting' after Zerodha recovered and 3 more minutes (seeds [1032, 1076]) | 1 run(s): says closed while 1 order(s) are still waiting on Zerodha (seeds [1080])
   - Why it matters: 3 of 200 random runs ended badly. (1) Seeds 1032 and 1076: one of OUR OWN orders stays open and Zerodha will not cancel it. The combo says 'exiting' and 'not closed yet' for ever, with no popup that names the order. In 1032 you had already closed the position by hand, so the message was also untrue. (2) Seed 1080: the exit failed 3 times, you closed the position by hand, and the combo then said CLOSED while your old stoploss order was still waiting on Zerodha. That old order can open a new position if it triggers.
   - Suggested fix: (1) When our own order will not cancel, raise a popup that names the order and says 'cancel it on Zerodha'. If the position is already closed, show 'order waiting' as is done for your old orders. (2) When a failed exit turns into closed because you closed it by hand, also look for waiting old orders and GTTs on those legs and warn, as after a normal exit.
4. **NOTE**: The position grows during the exit (you sell more on Zerodha). 65 extra units you added stay open and the website does not mention them (status 'exit incomplete')
   - Why it matters: If you sell more on Zerodha during an exit, the website only closes what it was protecting. The extra stays open. That is safe (it never flips the position) but it should be mentioned.
   - Suggested fix: At the end of an exit, if a leg still shows a position, say 'X units are still open on Zerodha' in the popup.
5. **NOTE**: The market closes in the middle of the exit. status after the close: exit incomplete, 3 order(s)
   - Why it matters: An exit that is still not finished when the market closes ends as 'exit incomplete'. That is correct. It is here so you know that no order is sent after the close.
   - Suggested fix: Nothing to change.
6. **NOTE**: Every second slice is refused. 10 lots stayed open, status 'exit incomplete'
   - Why it matters: If Zerodha refuses some slices of a big exit, the rest closes, the refused part is tried again, and after 3 tries the website stops with part of the position still open. You are told, and you must finish it by hand.
   - Suggested fix: Nothing to fix in the website. Be aware that a big exit can end partly done.
7. **NOTE**: More slices than Zerodha allows (assumed maximum 3). 250 lots stay open, status 'exit incomplete': if Zerodha limits the number of slices the website cannot close an exit this big. Close it on Zerodha in parts.
   - Why it matters: If Zerodha limits how many slices one slicing request may have (this test assumes 3, the real number is not known), a very large exit is refused 3 times and left to you.
   - Suggested fix: Test the biggest exit you plan with 1 or 2 real lots first to learn the freeze limit, and ask Zerodha how many slices one request may have. If it is limited, the website can send a very large exit in several slicing requests.
8. **NOTE**: WebSocket dead: the stoploss fires from backup prices. 4 reads of Zerodha (/portfolio/positions, /orders, /portfolio/positions, /orders) come before the first order, about 0.15 s each: positions and orders are read twice, which adds about 0.3 s
   - Why it matters: From the price move to the first exit order, backup prices need about 1.7 s and live prices about 0.9 s. Of that, 0.3 s is a second reading of positions and orders that is not needed.
   - Suggested fix: Use the positions and orders that were just read, and send the order right away.
9. **NOTE**: WebSocket alive: the stoploss fires from live prices. 4 reads of Zerodha (/portfolio/positions, /orders, /portfolio/positions, /orders) come before the first order, about 0.15 s each: positions and orders are read twice, which adds about 0.3 s
   - Why it matters: About 0.9 s passes between the price crossing the level and the first order. The website first reads positions and orders (0.15 s per request, Zerodha's limit is 10 a second), and it reads them twice.
   - Suggested fix: Read once, then send. That saves about 0.3 s.
10. **NOTE**: A price spike that lasts less than a second, on backup prices. a spike shorter than one backup request is not seen. Known limit of backup prices (about 1 s).
   - Why it matters: On backup prices (one request a second) a price move shorter than the gap between two requests is not seen. On live WebSocket prices it is seen.
   - Suggested fix: Known limit of backup prices. The faster backup start (1 second) and the 5-second WebSocket reconnect keep this window short.
11. **NOTE**: The same with the default daily limit of 20. with the limit at 20, 10 of 20 combos were NOT exited. They show 'exit incomplete' and a popup.
   - Why it matters: With the limit at 20, only 20 legs can be exited a day. In a bad day with 20 combos of 2 legs, 10 combos are not exited, and the website only tells you.
   - Suggested fix: Choose the limit with your real maximum in mind (a limit is only a guard against a bug). Unlimited is available on the Settings page.
12. **NOTE**: 50 combos of 1 leg hit the stoploss together. the last of 50 exits was sent 232.0 s after the price crossed the level, because every request waits its turn (0.15 s each)
   - Why it matters: Exits run one after another, and each one makes about 14 requests of 0.15 s. The 50th exit is sent minutes late. You have fewer combos, but 10 combos still means the last one waits about 35 seconds.
   - Suggested fix: Same as the real-time finding: one shared read per loop, first orders for all combos first, clean-up after.
13. **NOTE**: 40 wrong-password logins at once, then the right one. right after the attack the owner is locked out too (same address). It is a safe default, but an attacker who knows your username can keep you out for as long as they keep trying.
   - Why it matters: After 5 wrong tries from one address the login is locked for 5 minutes, which also locks you out if someone hammers your username from the same address. This is a safe default.
   - Suggested fix: Nothing to change now. Later: lock per address and username, so you can still log in from your own address.
