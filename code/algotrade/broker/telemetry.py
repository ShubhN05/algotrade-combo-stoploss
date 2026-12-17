"""Counts what is sent to and received from Zerodha, for the Terminal page.

Only paths, status codes and timings are kept: never keys, tokens or addresses.
"""
import threading
import time
from collections import deque

# name, paths that start with, Zerodha's limit per second
GROUPS = (
    ("Positions", "/portfolio/positions", 10),
    ("Trades", "/trades", 10),
    ("Holdings", "/portfolio/holdings", 10),
    ("Price quote (backup)", "/quote", 1),
    ("Instrument list", "/instruments", 10),
    ("Login", "/session", 10),
    ("Orders", "/orders", 10),          # this build never sends any
)


class Telemetry:
    def __init__(self, clock=time.time):
        self.clock = clock
        self._lock = threading.Lock()
        self._rows = {name: {"times": deque(), "today": 0, "errors": 0, "total_ms": 0.0,
                             "last_ms": None, "peak": 0} for name, _, _ in GROUPS}
        self._day = self._date()
        self._log = deque(maxlen=200)
        self._messages, self._ticks = deque(), deque()
        self.connected = False
        self.connected_since = None
        self.connects = self.disconnects = self.bytes = 0
        self.last_message = None
        self.last_problem = ""
        self.ping_ms = None
        self.price_delay = None

    def _date(self):
        return time.strftime("%Y-%m-%d", time.localtime(self.clock()))

    def _trim(self, queue, now, seconds=60):
        while queue and now - (queue[0][0] if isinstance(queue[0], tuple) else queue[0]) >= seconds:
            queue.popleft()

    # ----- ordinary requests -----

    def request(self, path: str, status: int, ms: float):
        path = path.split("?")[0]
        name = next((n for n, prefix, _ in GROUPS if path.startswith(prefix)), None)
        if name is None:
            return
        with self._lock:
            now = self.clock()
            if self._date() != self._day:
                self._day = self._date()
                for row in self._rows.values():
                    row.update(today=0, errors=0, total_ms=0.0, peak=0)
            row = self._rows[name]
            row["times"].append(now)
            self._trim(row["times"], now)
            row["today"] += 1
            row["errors"] += status != 200
            row["total_ms"] += ms
            row["last_ms"] = ms
            row["peak"] = max(row["peak"], sum(1 for t in row["times"] if now - t < 1))
            self._log.appendleft({"ts": now, "path": path, "status": status,
                                  "ms": round(ms), "ok": status == 200})

    # ----- the live feed -----

    def feed_connected(self):
        with self._lock:
            self.connected, self.connected_since = True, self.clock()
            self.connects += 1
            self._event("WebSocket connected", True)

    def feed_disconnected(self, reason: str):
        with self._lock:
            self.connected, self.connected_since, self.ping_ms = False, None, None
            self.disconnects += 1
            self.last_problem = str(reason)[:60]
            self._event(f"WebSocket interrupted ({self.last_problem})", False)

    def _event(self, text, ok):
        self._log.appendleft({"ts": self.clock(), "path": text, "status": None, "ms": None, "ok": ok})

    def note(self, text, ok=False):
        """A line for the Live log on the Terminal page."""
        with self._lock:
            self._event(text, ok)

    def feed_message(self, size: int):
        with self._lock:
            now = self.clock()
            self.last_message = now
            self.bytes += size
            if size > 1:                       # one byte is only the "alive" signal
                self._messages.append(now)
                self._trim(self._messages, now)

    def feed_ticks(self, count: int, newest_exchange_time: int):
        with self._lock:
            now = self.clock()
            self._ticks.append((now, count))
            self._trim(self._ticks, now)
            if newest_exchange_time:
                self.price_delay = max(0.0, now - newest_exchange_time)

    def feed_ping(self, ms: float):
        with self._lock:
            self.ping_ms = ms

    def heartbeat_age(self):
        with self._lock:
            return None if self.last_message is None else self.clock() - self.last_message

    # ----- reading -----

    def snapshot(self) -> dict:
        with self._lock:
            now = self.clock()
            requests = []
            for name, _, limit in GROUPS:
                row = self._rows[name]
                self._trim(row["times"], now)
                requests.append({
                    "name": name, "limit_per_second": limit,
                    "last_second": sum(1 for t in row["times"] if now - t < 1),
                    "last_minute": len(row["times"]), "today": row["today"],
                    "peak_per_second": row["peak"], "errors": row["errors"],
                    "last_ms": None if row["last_ms"] is None else round(row["last_ms"]),
                    "average_ms": round(row["total_ms"] / row["today"]) if row["today"] else None})
            self._trim(self._messages, now)
            self._trim(self._ticks, now)
            feed = {
                "connected": self.connected,
                "connected_seconds": None if self.connected_since is None else round(now - self.connected_since),
                "connects": self.connects, "disconnects": self.disconnects,
                "last_problem": self.last_problem,
                "messages_last_minute": len(self._messages),
                "ticks_last_minute": sum(count for _, count in self._ticks),
                "kilobytes": round(self.bytes / 1024, 1),
                "seconds_since_message": None if self.last_message is None else round(now - self.last_message, 1),
                "ping_ms": None if self.ping_ms is None else round(self.ping_ms),
                "price_delay_seconds": None if self.price_delay is None else round(self.price_delay, 1)}
            return {"requests": requests, "feed": feed, "log": list(self._log)[:80]}
