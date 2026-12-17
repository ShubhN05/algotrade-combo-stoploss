"""Zerodha's live price feed (WebSocket)."""
import json
import struct
import threading
import time
import urllib.parse

URL = "wss://ws.kite.trade"
SILENCE_SECONDS = 5              # not even a heartbeat: reconnect
BACKOFF = (1, 2, 3, 5)           # seconds before the next try; never longer than 5 (backup prices cover the gap)
PING_EVERY_SECONDS = 10


def _price(packet, offset):
    return struct.unpack_from(">i", packet, offset)[0] / 100


def _parse_packet(packet):
    size = len(packet)
    if size < 8:
        return None
    token = struct.unpack_from(">i", packet, 0)[0]
    tick = {"token": token, "last": _price(packet, 4), "bid": None, "ask": None,
            "ts": 0, "kind": "trade"}
    if size in (28, 32):                          # index
        tick.update(kind="index", high=_price(packet, 8), low=_price(packet, 12),
                    open=_price(packet, 16), close=_price(packet, 20))
        if size == 32:
            tick["ts"] = struct.unpack_from(">i", packet, 28)[0]
    elif size == 184:                             # full mode, with order book
        tick["ts"] = struct.unpack_from(">i", packet, 60)[0]
        tick["traded"] = struct.unpack_from(">i", packet, 44)[0]      # when this price last traded
        tick["bid"] = _price(packet, 68) or None      # best buyer
        tick["ask"] = _price(packet, 128) or None     # best seller
    elif size not in (8, 44):
        return None
    return tick


def parse_frame(data: bytes) -> list:
    """Splits one binary message into ticks. Heartbeats and damaged data give nothing."""
    if len(data) < 2:
        return []
    count, offset, ticks = struct.unpack_from(">h", data, 0)[0], 2, []
    for _ in range(max(0, count)):
        if offset + 2 > len(data):
            break
        size = struct.unpack_from(">h", data, offset)[0]
        packet = data[offset + 2:offset + 2 + size]
        offset += 2 + size
        tick = _parse_packet(packet) if len(packet) == size else None
        if tick:
            ticks.append(tick)
    return ticks


class KiteFeed:
    def __init__(self, api_key, access_token, on_binary, on_text, telemetry=None):
        self.telemetry = telemetry
        self._url = f"{URL}?{urllib.parse.urlencode({'api_key': api_key, 'access_token': access_token})}"
        self.on_binary, self.on_text = on_binary, on_text
        self.tokens = set()
        self._socket = None
        self._forced = None                    # why the website itself cut the connection, if it did
        self._lock = threading.Lock()
        self._stop = threading.Event()

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def stop(self):
        self._stop.set()
        socket = self._socket
        if socket:
            socket.close()

    def reconnect(self, reason):
        """Cuts the connection on purpose; the loop below connects again at once."""
        self._forced = reason
        socket = self._socket
        if socket:
            try:
                socket.close()
            except Exception:
                pass

    def _send_subscription(self, socket, tokens):
        if tokens:
            socket.send(json.dumps({"a": "subscribe", "v": tokens}))
            socket.send(json.dumps({"a": "mode", "v": ["full", tokens]}))

    def subscribe(self, tokens):
        with self._lock:
            new = sorted(set(tokens) - self.tokens)
            self.tokens |= set(new)
            if self._socket and new:
                try:
                    self._send_subscription(self._socket, new)
                except Exception:               # the reconnect loop subscribes again
                    pass

    def _ping(self, socket):
        """Measures the round trip to Zerodha without holding up prices."""
        def measure():
            try:
                started = time.perf_counter()
                if socket.ping().wait(5):
                    self.telemetry.feed_ping((time.perf_counter() - started) * 1000)
            except Exception:                # the main loop handles a broken connection
                pass
        threading.Thread(target=measure, daemon=True).start()

    def _run(self):
        from websockets.sync.client import connect
        attempt = 0
        while not self._stop.is_set():
            try:
                with connect(self._url, max_size=2 ** 22, open_timeout=10) as socket:
                    with self._lock:
                        self._socket = socket
                        self._send_subscription(socket, sorted(self.tokens))
                    if self.telemetry:
                        self.telemetry.feed_connected()
                    next_ping = 0
                    while not self._stop.is_set():
                        if self.telemetry and time.monotonic() >= next_ping:
                            next_ping = time.monotonic() + PING_EVERY_SECONDS
                            self._ping(socket)
                        message = socket.recv(timeout=SILENCE_SECONDS)
                        attempt = 0
                        if self.telemetry:
                            self.telemetry.feed_message(len(message))
                        if isinstance(message, bytes):
                            self.on_binary(message)
                        else:
                            self.on_text(message)
            except Exception as error:          # never print the address: it holds the token
                reason, self._forced = self._forced or type(error).__name__, None
                if not self._stop.is_set():
                    print(f"Live feed interrupted ({reason}), reconnecting")
                    if self.telemetry:
                        self.telemetry.feed_disconnected(reason)
            finally:
                self._socket = None
            self._stop.wait(BACKOFF[min(attempt, len(BACKOFF) - 1)])
            attempt += 1
