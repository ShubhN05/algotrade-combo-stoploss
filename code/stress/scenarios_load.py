"""Groups D, E and G: heavy load, a whole trading day fast-forwarded, and the website under attack or abuse."""
import json
import random
import statistics
import tempfile
import threading
import time
import tracemalloc
from contextlib import contextmanager
from http.client import HTTPConnection
from pathlib import Path

import psutil

from stress.kit import KEY, LOT, StressSite, safety, scenario
from stress.scenarios_exit import site

D = "D. Heavy load"
E = "E. A whole day, fast-forwarded"
G = "G. The website itself"

BUDGET_MS = 250                       # the rules loop runs every 250 ms
FULL_DAY = {"minutes": 375}           # 9:15 to 15:30; `--quick` lowers this


def build_legs(s, count, quantity=-LOT, price=190.0, entry=182.0):
    keys = []
    for n in range(count):
        keys.append(s.fake.add_leg(f"NIFTY26DEC{20000 + n}CE", quantity, price=price, entry=entry,
                                   strike=20000 + n))
    s.broker.run_once()
    s.refresh()
    return keys


def tick_all(s, price):
    from fake_kite import frame, full_packet
    packets = [full_packet(token, price, price - 0.1, price + 0.1, int(s.clock.now))
               for token, _, _ in s.fake.extra.values()]
    for chunk in range(0, len(packets), 40):                  # Zerodha sends many instruments in one message
        s.broker.on_binary(frame(*packets[chunk:chunk + 40]))


def percentile(values, share):
    values = sorted(values)
    return values[min(len(values) - 1, int(len(values) * share))] if values else 0


# ===================== D. Heavy load =====================

def idle_load(c, legs):
    with site(lots=0, positions=False) as s:
        keys = build_legs(s, legs)
        combos = []
        for n in range(0, legs, 2):
            combos.append(s.combo(keys=tuple(keys[n:n + 2]), stoploss=-10_000_000))
        steps, state_times, size = [], [], 0
        for i in range(240):
            s.clock.advance(0.5)
            tick_all(s, 190.0 + (i % 5) * 0.05)
            started = time.perf_counter()
            s.broker.run_once()
            s.engine.step()
            steps.append((time.perf_counter() - started) * 1000)
            if i % 20 == 0:
                started = time.perf_counter()
                size = len(json.dumps(s.engine.state()))
                state_times.append((time.perf_counter() - started) * 1000)
        p50, p95 = percentile(steps, 0.5), percentile(steps, 0.95)
        c.metric("positions", legs)
        c.metric("combos", len(combos))
        c.metric("rules loop median (ms)", round(p50, 1))
        c.metric("rules loop 95th percentile (ms)", round(p95, 1))
        c.metric("rules loop worst (ms)", round(max(steps), 1))
        c.metric("building the screen data (ms)", round(statistics.median(state_times), 1))
        c.metric("screen data size (KB)", round(size / 1024))
        c.expect(p95 <= BUDGET_MS, f"the rules loop takes {p95:.0f} ms (95th percentile), more than its {BUDGET_MS} ms interval")
        if p95 > BUDGET_MS / 2:
            c.note(f"the rules loop uses more than half of its {BUDGET_MS} ms budget at {legs} positions")
        c.expect(not s.alerts(), f"false alarms: {[a['kind'] for a in s.alerts()]}")


scenario(D, "40 positions in 20 combos, one price update a second", f"How long one rules loop takes. Budget {BUDGET_MS} ms.")(lambda c: idle_load(c, 40))
scenario(D, "200 positions in 100 combos", "The same with five times more.")(lambda c: idle_load(c, 200))
scenario(D, "500 positions in 250 combos", "A very large account.")(lambda c: idle_load(c, 500))


def mass_fire(c, combos, per_combo, limit):
    with site(lots=0, positions=False, exit_limit=limit) as s:
        keys = build_legs(s, combos * per_combo)
        groups = [tuple(keys[n * per_combo:(n + 1) * per_combo]) for n in range(combos)]
        ids = [s.combo(keys=g, stoploss=-3000 * per_combo) for g in groups]
        s.fake.prices = {}
        start = dict(s.held())
        began = s.clock.now
        s.fake.price = 230.0
        for _ in range(5):
            s.clock.advance(0.3)
            tick_all(s, 230.0)
            s.broker.run_once()
            s.engine.step()
        s.run(300)
        statuses = [s.status(i) for i in ids]
        closed = sum(1 for x in statuses if x == "closed")
        c.metric("combos", combos)
        c.metric("legs", combos * per_combo)
        c.metric("closed", closed)
        c.metric("not closed", combos - closed)
        c.metric("virtual seconds until all done", round(s.clock.now - began, 1))
        first_orders = [r[0] for r in s.fake.order_requests]
        c.metric("first order after (s)", round(min(first_orders) - began, 1) if first_orders else None)
        c.metric("last order after (s)", round(max(first_orders) - began, 1) if first_orders else None)
        safety(s, start, c)
        return s, statuses, closed


@scenario(D, "20 combos of 2 legs hit the stoploss together (no daily limit)", "40 exit orders at once. Zerodha allows 10 requests a second.")
def d_mass_unlimited(c):
    s, statuses, closed = mass_fire(c, 20, 2, "unlimited")
    c.expect(closed == 20, f"only {closed} of 20 combos closed: {sorted(set(statuses))}")


@scenario(D, "The same with the default daily limit of 20", "The first 20 legs close, the rest must be refused and told.")
def d_mass_limited(c):
    s, statuses, closed = mass_fire(c, 20, 2, 20)
    c.expect(closed == 10, f"{closed} combos closed, expected 10 (20 legs)")
    c.expect(all(x in ("closed", "exit incomplete") for x in statuses), f"statuses: {sorted(set(statuses))}")
    c.note(f"with the limit at 20, {20 - closed} of 20 combos were NOT exited. They show 'exit incomplete' and a popup.")


@scenario(D, "50 combos of 1 leg hit the stoploss together", "100 requests of reading plus 50 orders. How long until the last one is sent?")
def d_mass_50(c):
    s, statuses, closed = mass_fire(c, 50, 1, "unlimited")
    c.expect(closed == 50, f"only {closed} of 50 closed")
    last = c.metrics.get("last order after (s)")
    if last and last > 10:
        c.note(f"the last of 50 exits was sent {last} s after the price crossed the level, because every request waits its turn (0.15 s each)")


@scenario(D, "8 combos hit the stoploss together and a 9th does 3 s later (REAL waiting, about 30 s)", "While exits run, are other combos still watched, and does the screen still answer?")
def d_real_time_mass_exit(c):
    from stress.kit import RealClock
    with site(lots=0, positions=False, exit_limit="unlimited", real_time=True) as s:
        legs = build_legs_real(s, 9)
        ids = [s.combo(keys=(k,), stoploss=-2000) for k in legs]
        canary = ids[8]
        stop, latency, sent = [False], [], {}

        def push():
            """Every instrument ticks at its own price, 190 unless the test moved it."""
            for name, (token, _, _) in s.fake.extra.items():
                s.tick(token, s.fake.prices.get(f"NFO:{name}", 190.0))

        def rules():
            while not stop[0]:
                push()
                s.broker.run_once()
                s.engine.step()
                time.sleep(0.05)

        def screen():
            while not stop[0]:
                started = time.perf_counter()
                s.engine.state()
                latency.append((time.perf_counter() - started) * 1000)
                time.sleep(0.2)

        for _ in range(3):
            push(); s.broker.run_once(); s.engine.step(); time.sleep(0.2)
        origin = s.clock()
        original = s.fake._place

        def watch(form):
            sent.setdefault(form["tradingsymbol"], s.clock() - origin)
            return original(form)

        s.fake._place = watch
        names = list(s.fake.extra)

        threading.Thread(target=rules, daemon=True).start()
        threading.Thread(target=screen, daemon=True).start()
        for name in names[:8]:
            s.fake.prices[f"NFO:{name}"] = 230.0
        time.sleep(3)
        s.fake.prices[f"NFO:{names[8]}"] = 230.0                  # the 9th crosses its stoploss 3 s later
        crossed = s.clock() - origin
        for _ in range(240):
            time.sleep(0.25)
            if all(s.status(i) in ("closed", "exit incomplete") for i in ids):
                break
        stop[0] = True
        time.sleep(0.5)
        late = round(sent.get(names[8], 999) - crossed, 1)
        first_eight = [sent.get(n, 999) for n in names[:8]]
        c.metric("the first 8 combos' orders went out between (s after the price move)", f"{min(first_eight):.1f} and {max(first_eight):.1f}")
        worst = round(max(latency or [0]))
        c.metric("combos closed", sum(1 for i in ids if s.status(i) == "closed"))
        c.metric("total seconds", round(s.clock() - origin, 1))
        c.metric("the 9th combo's order went out this many seconds after its price crossed", late)
        c.metric("slowest answer of the screen data (ms)", worst)
        c.metric("screen data requests slower than 2 s", f"{sum(1 for x in latency if x > 2000)} of {len(latency)}")
        c.expect(late <= 5, f"a watching combo's stoploss waited {late} s because other exits were running (rules loop busy)")
        c.expect(worst <= 3000, f"the screen data was blocked for {worst} ms while exits ran (it needs the same lock)")
        c.expect(all(s.status(i) == "closed" for i in ids), f"statuses {sorted(set(s.status(i) for i in ids))}")


def build_legs_real(s, count):
    keys = [s.fake.add_leg(f"NIFTY26DEC{20000 + n}CE", -LOT, strike=20000 + n) for n in range(count)]
    s.broker.run_once()
    time.sleep(3.2)
    s.broker.run_once()
    return keys


def hit(port, cookie, path, results):
    started = time.perf_counter()
    try:
        connection = HTTPConnection("127.0.0.1", port, timeout=10)
        connection.request("GET", path, headers={"Cookie": cookie})
        response = connection.getresponse()
        response.read()
        results.append((response.status, (time.perf_counter() - started) * 1000))
        connection.close()
    except Exception as error:
        results.append((type(error).__name__, (time.perf_counter() - started) * 1000))


@contextmanager
def web():
    from test_web import serve_site, signed_in
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        generator = serve_site(Path(folder), demo=True)
        website = next(generator)
        try:
            signed_in(website)
            yield website
        finally:
            try:
                next(generator)
            except StopIteration:
                pass


def many_browsers(c, browsers, each):
    with web() as website:
        results = []

        def browser():
            for _ in range(each):
                hit(website.port, website.cookie, "/api/state", results)

        threads = [threading.Thread(target=browser) for _ in range(browsers)]
        started = time.perf_counter()
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        took = time.perf_counter() - started
        times = [ms for status, ms in results if status == 200]
        bad = [status for status, _ in results if status != 200]
        c.metric("browsers", browsers)
        c.metric("requests", len(results))
        c.metric("requests per second", round(len(results) / took))
        c.metric("median (ms)", round(percentile(times, 0.5)))
        c.metric("95th percentile (ms)", round(percentile(times, 0.95)))
        c.metric("slowest (ms)", round(max(times or [0])))
        c.expect(not bad, f"{len(bad)} of {len(results)} requests failed: {sorted(set(map(str, bad)))}")
        c.expect(percentile(times, 0.95) < 2000, f"95th percentile {percentile(times, 0.95):.0f} ms, more than 2 seconds")
        if percentile(times, 0.95) > 500:
            c.note("the screen data takes more than half a second under this load")
        c.expect(len(website.app.users.list()) >= 1, "the website lost its users")


scenario(D, "10 browsers each asking for the screen data 30 times", "A team using the website together.")(lambda c: many_browsers(c, 10, 30))
scenario(D, "60 browsers each asking 20 times", "Far more people than you will ever have.")(lambda c: many_browsers(c, 60, 20))


# ===================== E. A whole day =====================

@scenario(E, "A full trading day, 9:15 to 15:30, with 30 combos and moving prices", "Does anything grow or slow down over 6 hours? Memory, database, speed, alerts.")
def e_full_day(c):
    minutes = FULL_DAY["minutes"]
    rng = random.Random(7)
    with site(lots=0, positions=False, when=(2026, 12, 4, 9, 14, 40), exit_limit="unlimited") as s:
        keys = build_legs(s, 60)
        combos = [s.combo(keys=tuple(keys[n:n + 2]), stoploss=-9000, target=12000) for n in range(0, 60, 2)]
        prices = {token: 190.0 for token, _, _ in s.fake.extra.values()}
        process = psutil.Process()
        tracemalloc.start()
        db = Path(s.path)
        steps_early, steps_late, memory, sizes = [], [], [], []
        total = minutes * 60
        for second in range(total):
            for token in prices:
                prices[token] = max(1.0, prices[token] + rng.gauss(0, 0.25))
            s.clock.advance(1.0)
            from fake_kite import frame, full_packet
            packets = [full_packet(t, p, p - 0.1, p + 0.1, int(s.clock.now)) for t, p in prices.items()]
            for chunk in range(0, len(packets), 40):
                s.broker.on_binary(frame(*packets[chunk:chunk + 40]))
            started = time.perf_counter()
            s.broker.run_once()
            s.engine.step()
            took = (time.perf_counter() - started) * 1000
            if second < 600:
                steps_early.append(took)
            if second >= total - 600:
                steps_late.append(took)
            if second % 1800 == 0:
                memory.append((second // 60, round(process.memory_info().rss / 1e6),
                               round(tracemalloc.get_traced_memory()[0] / 1e6, 1)))
                sizes.append((second // 60, db.stat().st_size // 1024 if db.exists() else 0))
        tracemalloc.stop()
        state = s.engine.state()
        alerts, activity = len(s.engine.repo.alerts()), len(s.engine.repo.activity(100000))
        early, late = statistics.median(steps_early), statistics.median(steps_late)
        c.metric("minutes simulated", minutes)
        c.metric("rules loop, first 10 minutes (median ms)", round(early, 2))
        c.metric("rules loop, last 10 minutes (median ms)", round(late, 2))
        c.metric("process memory at the end (MB)", memory[-1][1] if memory else None)
        c.metric("Python memory growth (MB)", round(memory[-1][2] - memory[0][2], 1) if len(memory) > 1 else 0)
        c.metric("database size at the end (KB)", sizes[-1][1] if sizes else None)
        c.metric("alerts saved", alerts)
        c.metric("activity lines saved", activity)
        c.metric("combos closed", sum(1 for cd in state["combos"] if cd["status"] == "closed"))
        c.table("full day: memory and database", [{"minute": m, "process MB": r, "python MB": p} for m, r, p in memory]
                + [{"minute": m, "database KB": k} for m, k in sizes])
        c.expect(late <= max(early * 3, 5), f"the rules loop slowed from {early:.1f} ms to {late:.1f} ms during the day")
        c.expect(not memory or memory[-1][2] - memory[0][2] < 50, f"Python memory grew {memory[-1][2] - memory[0][2]:.0f} MB in one day")
        c.expect(alerts < 200, f"{alerts} alerts in one day")
        c.expect(activity < 5000, f"{activity} activity lines in one day")


# ===================== G. The website itself =====================

@scenario(G, "Strange and broken requests", "Bad JSON, huge bodies, a JSON bomb, wrong methods, path tricks. Never a 500 and never a hang.")
def g_malformed(c):
    with web() as website:
        cases = [
            ("not json", "POST", "/api/combine", dict(raw="not json")),
            ("empty body", "POST", "/api/combine", dict(raw="")),
            ("JSON null", "POST", "/api/combine", dict(raw="null")),
            ("JSON list", "POST", "/api/combine", dict(raw="[]")),
            ("JSON number", "POST", "/api/combine", dict(raw="12345")),
            ("legs is a string", "POST", "/api/combine", dict(body={"legs": "abc"})),
            ("legs holds numbers", "POST", "/api/combine", dict(body={"legs": [1, 2, 3]})),
            ("5000 unknown legs", "POST", "/api/combine", dict(body={"legs": [f"NFO:X{n}:NRML" for n in range(5000)]})),
            ("name 100,000 characters", "POST", "/api/combine", dict(body={"legs": [], "name": "x" * 100000})),
            ("emoji and control characters", "POST", "/api/combine", dict(body={"legs": [], "name": "😀\x00\x1b[31m"})),
            ("JSON nested 50,000 deep", "POST", "/api/combine", dict(raw="[" * 50000 + "]" * 50000)),
            ("6 MB body", "POST", "/api/combine", dict(raw="a" * 6_000_000)),
            ("NaN in a rule", "POST", "/api/combo/1/rule", dict(raw='{"changes": {"stoploss": NaN}, "version": 1}')),
            ("rule value 1e400", "POST", "/api/combo/1/rule", dict(raw='{"changes": {"stoploss": 1e400}, "version": 1}')),
            ("missing X-AlgoTrade header", "POST", "/api/combine", dict(body={"legs": []}, headers={"Content-Type": "application/json"})),
            ("PUT method", "PUT", "/api/state", dict()),
            ("DELETE method", "DELETE", "/api/state", dict()),
            ("path with ..", "GET", "/../../etc/passwd", dict()),
            ("path with encoded ..", "GET", "/%2e%2e/%2e%2e/code/algotrade/config.py", dict()),
            ("URL of 100,000 characters", "GET", "/" + "a" * 100000, dict()),
            ("unknown API", "GET", "/api/nothing", dict()),
        ]
        rows = []
        for label, method, path, kwargs in cases:
            started = time.perf_counter()
            try:
                status = website.call(method, path, **kwargs)[0]
            except Exception as error:
                status = f"connection error ({type(error).__name__})"
            took = round((time.perf_counter() - started) * 1000)
            rows.append({"request": label, "answer": status, "ms": took})
            if status == 500:
                c.expect(False, f"{label}: the website answered 500 (an internal error)")
            if took > 4000:
                c.expect(False, f"{label}: took {took} ms")
            if isinstance(status, str) and "000" not in label and "MB" not in label:
                c.note(f"{label}: {status}")
        alive = website.call("GET", "/api/state")[0]
        c.expect(alive == 200, f"after all of that the website answers {alive} to a normal request")
        c.table("strange requests", rows)
        c.metric("requests tried", len(cases))


@scenario(G, "40 wrong-password logins at once, then the right one", "Does the lockout work, and does it lock the owner out for long?")
def g_login_flood(c):
    from test_web import PASSWORD
    with web() as website:
        website.call("POST", "/api/logout", {})
        results = []

        def attack():
            for _ in range(5):
                try:
                    status, body = website.call("POST", "/api/login", {"name": "owner", "password": "wrong-password-1", "code": "000000"}, cookie=False)
                    results.append((status, "Locked" in body.decode("utf-8", "replace")))
                except Exception as error:
                    results.append((type(error).__name__, False))

        threads = [threading.Thread(target=attack) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        counts = {}
        for status, locked_now in results:
            label = f"{status}{' (locked)' if locked_now else ''}"
            counts[label] = counts.get(label, 0) + 1
        c.metric("answers to the wrong passwords", json.dumps(counts))
        c.expect(not any(s in (500, "RemoteDisconnected", "ConnectionResetError") for s, _ in results), f"errors under attack: {counts}")
        c.expect(any(locked for _, locked in results), "no lockout: 40 wrong passwords in a row were all just refused")
        status, data = website.json("POST", "/api/login", {"name": "owner", "password": PASSWORD, "code": ""}, cookie=False)
        c.metric("the owner's own login right after", f"{status} {data.get('error', data.get('code', ''))[:70]}")
        if "locked" in str(data).lower() or status in (429, 423):
            c.note("right after the attack the owner is locked out too (same address). It is a safe default, but an attacker who "
                   "knows your username can keep you out for as long as they keep trying.")


@scenario(G, "The server keeps answering while a rules loop is busy", "The screen must not freeze while many combos are being watched and exits run.")
def g_responsive_during_exits(c):
    with site(lots=0, positions=False, exit_limit="unlimited") as s:
        keys = build_legs(s, 40)
        for n in range(0, 40, 2):
            s.combo(keys=tuple(keys[n:n + 2]), stoploss=-5000)
        s.fake.price = 230.0
        tick_all(s, 230.0)
        times = []
        for _ in range(60):
            started = time.perf_counter()
            s.clock.advance(0.5)
            s.broker.run_once()
            s.engine.step()
            json.dumps(s.engine.state())
            times.append((time.perf_counter() - started) * 1000)
        c.metric("slowest loop + screen data while 20 exits run (ms)", round(max(times)))
        c.metric("typical loop (ms)", round(sorted(times)[len(times) // 2]))
        c.expect(max(times) < 3000, f"one loop took {max(times):.0f} ms while exits were running")
        if max(times) >= 1000:
            c.note(f"the first loop took {max(times):.0f} ms of computing: 20 combos start their exits in the same loop and the "
                   "website saves each one to its database (about 70 saves). It depends on the disk and is not a Zerodha wait.")
