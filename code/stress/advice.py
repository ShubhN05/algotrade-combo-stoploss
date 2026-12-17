"""Plain-words advice for each finding. The key is a piece of the scenario name."""
ADVICE = {
    "8 combos hit the stoploss together": {
        "why": "While one exit waits for Zerodha, the website holds its main lock. Other combos are not checked, and the screen cannot get its data, until that exit's turn is over. In a fast market, when many combos hit together, a combo that crosses its stoploss a few seconds later can wait about 20 seconds, and the screen freezes for about 10 seconds. After 15 seconds of silence the screen shows 'the website has stopped answering'.",
        "fix": "Read positions and orders from Zerodha once per loop and share the answer between all combos. Send the first exit order of every combo before doing any clean-up reads. Never wait for Zerodha while holding the lock that the screen and the rules need.",
    },
    "50 combos of 1 leg": {
        "why": "Exits run one after another, and each one makes about 14 requests of 0.15 s. The 50th exit is sent minutes late. You have fewer combos, but 10 combos still means the last one waits about 35 seconds.",
        "fix": "Same as the real-time finding: one shared read per loop, first orders for all combos first, clean-up after.",
    },
    "A price of zero": {
        "why": "A price of 0 (an option that has not traded yet, or a broken tick) is believed. For a bought option it looks like a total loss, so the stoploss fires and the website SELLS the option for real.",
        "fix": "Ignore a price of 0 (or a price that jumped more than, say, 50% in one tick without a trade) and keep the last good price. Tell you if prices stay bad for a few seconds.",
    },
    "Random chaos": {
        "why": "3 of 200 random runs ended badly. (1) Seeds 1032 and 1076: one of OUR OWN orders stays open and Zerodha will not cancel it. The combo says 'exiting' and 'not closed yet' for ever, with no popup that names the order. In 1032 you had already closed the position by hand, so the message was also untrue. (2) Seed 1080: the exit failed 3 times, you closed the position by hand, and the combo then said CLOSED while your old stoploss order was still waiting on Zerodha. That old order can open a new position if it triggers.",
        "fix": "(1) When our own order will not cancel, raise a popup that names the order and says 'cancel it on Zerodha'. If the position is already closed, show 'order waiting' as is done for your old orders. (2) When a failed exit turns into closed because you closed it by hand, also look for waiting old orders and GTTs on those legs and warn, as after a normal exit.",
    },
    "The position grows during the exit": {
        "why": "If you sell more on Zerodha during an exit, the website only closes what it was protecting. The extra stays open. That is safe (it never flips the position) but it should be mentioned.",
        "fix": "At the end of an exit, if a leg still shows a position, say 'X units are still open on Zerodha' in the popup.",
    },
    "The market closes in the middle of the exit": {
        "why": "An exit that is still not finished when the market closes ends as 'exit incomplete'. That is correct. It is here so you know that no order is sent after the close.",
        "fix": "Nothing to change.",
    },
    "The same with the default daily limit": {
        "why": "With the limit at 20, only 20 legs can be exited a day. In a bad day with 20 combos of 2 legs, 10 combos are not exited, and the website only tells you.",
        "fix": "Choose the limit with your real maximum in mind (a limit is only a guard against a bug). Unlimited is available on the Settings page.",
    },
    "40 wrong-password logins": {
        "why": "After 5 wrong tries from one address the login is locked for 5 minutes, which also locks you out if someone hammers your username from the same address. This is a safe default.",
        "fix": "Nothing to change now. Later: lock per address and username, so you can still log in from your own address.",
    },
    "A price spike that lasts less than a second": {
        "why": "On backup prices (one request a second) a price move shorter than the gap between two requests is not seen. On live WebSocket prices it is seen.",
        "fix": "Known limit of backup prices. The faster backup start (1 second) and the 5-second WebSocket reconnect keep this window short.",
    },
    "WebSocket dead: the stoploss fires": {
        "why": "From the price move to the first exit order, backup prices need about 1.7 s and live prices about 0.9 s. Of that, 0.3 s is a second reading of positions and orders that is not needed.",
        "fix": "Use the positions and orders that were just read, and send the order right away.",
    },
    "WebSocket alive: the stoploss fires": {
        "why": "About 0.9 s passes between the price crossing the level and the first order. The website first reads positions and orders (0.15 s per request, Zerodha's limit is 10 a second), and it reads them twice.",
        "fix": "Read once, then send. That saves about 0.3 s.",
    },
}
