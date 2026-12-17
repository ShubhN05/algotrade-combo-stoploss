"""Talks to Zerodha. Reading is always allowed. Only three kinds of write exist here:
a market exit order, cancelling a plain order, deleting a GTT. They work only while the
website is Live (`may_send`), except cancelling our own waiting order when it stops.

Every request passes through `request`, which refuses anything not on the list.
Calls go over IPv4 only: that is the address registered at Zerodha.
"""
import gzip
import hashlib
import http.client
import json
import re
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = "https://api.kite.trade"
LOGIN = "https://kite.zerodha.com/connect/login"

READ_PATHS = ("/portfolio/positions", "/portfolio/holdings", "/trades", "/quote", "/orders",
              "/gtt/triggers", "/instruments/NFO", "/instruments/BFO", "/instruments/NSE",
              "/instruments/BSE")
SESSION_PATH = "/session/token"
ORDER_PATH = "/orders/regular"
CANCEL_PATH = re.compile(r"/orders/(regular|amo)/[0-9]+")
GTT_PATH = re.compile(r"/gtt/triggers/[0-9]+")
EXIT_EXCHANGES = ("NFO", "BFO")
EXIT_PRODUCTS = ("MIS", "NRML")
TAG = re.compile(r"[A-Za-z0-9]{1,20}")


class KiteError(Exception):
    pass


class SessionExpired(KiteError):
    pass


class KiteRefused(KiteError):
    """Zerodha answered and said no (wrong value, no margin ...): the request did nothing."""


class OrdersBlocked(Exception):
    """Raised before anything reaches the network."""


def connect_ipv4(address, timeout=None, source_address=None):
    """Like socket.create_connection, but only IPv4 addresses are tried."""
    host, port = address
    error = OSError("no IPv4 address found")
    for family, kind, proto, _, target in socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM):
        sock = socket.socket(family, kind, proto)
        try:
            sock.settimeout(timeout)
            if source_address:
                sock.bind(source_address)
            sock.connect(target)
            return sock
        except OSError as problem:
            sock.close()
            error = problem
    raise error


class _IPv4Connection(http.client.HTTPSConnection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = connect_ipv4


class _IPv4Handler(urllib.request.HTTPSHandler):
    def https_open(self, request):
        return self.do_open(_IPv4Connection, request, context=self._context)


_opener = urllib.request.build_opener(_IPv4Handler())


def _network(method, url, headers, body):
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with _opener.open(request, timeout=10) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()
    except OSError as error:
        raise KiteError(f"Zerodha not reachable ({type(error).__name__})")


class KiteClient:
    def __init__(self, api_key, access_token=None, transport=_network,
                 clock=time.monotonic, sleep=time.sleep, may_send=lambda: False):
        self.api_key, self.access_token = api_key, access_token
        self.transport, self.clock, self.sleep = transport, clock, sleep
        self.may_send = may_send           # asked again before every order: is the website Live?
        self.telemetry = None              # set by the broker, for the Terminal page
        self._lock = threading.Lock()
        self._next = {}

    def login_url(self) -> str:
        return f"{LOGIN}?{urllib.parse.urlencode({'v': 3, 'api_key': self.api_key})}"

    def _wait(self, path):
        """Stay under Zerodha's limits: quotes 1 a second, others 10 a second."""
        group, gap = ("quote", 1.1) if path == "/quote" else ("other", 0.15)
        with self._lock:
            now = self.clock()
            start = max(now, self._next.get(group, now))
            self._next[group] = start + gap
        if start > now:
            self.sleep(start - now)

    def _permitted(self, method, path, form, stopping) -> bool:
        if method == "GET" and path in READ_PATHS and form is None:
            return True
        if method == "POST" and path == SESSION_PATH:
            return True
        live = self.may_send()
        if method == "POST" and path == ORDER_PATH and form is not None:
            return live
        if method == "DELETE" and form is None and CANCEL_PATH.fullmatch(path):
            return live or stopping          # our own waiting order is always cancelled on stopping
        if method == "DELETE" and form is None and GTT_PATH.fullmatch(path):
            return live
        return False

    def request(self, method, path, params=None, form=None, stopping=False) -> bytes:
        if not self._permitted(method, path, form, stopping):
            raise OrdersBlocked(f"{method} {path} is not permitted")
        self._wait(path)
        url = BASE + path
        if params:
            url += "?" + urllib.parse.urlencode(params, doseq=True)
        headers = {"X-Kite-Version": "3", "User-Agent": "AlgoTrade"}
        if self.access_token:
            headers["Authorization"] = f"token {self.api_key}:{self.access_token}"
        body = None
        if form is not None:
            body = urllib.parse.urlencode(form).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        started = time.perf_counter()
        try:
            status, data = self.transport(method, url, headers, body)
        except KiteError:
            self._count(path, 0, started)
            raise
        self._count(path, status, started)
        if status == 200:
            return gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data
        try:
            error = json.loads(data)
        except ValueError:
            error = {}
        if error.get("error_type") == "TokenException":
            raise SessionExpired("Zerodha session ended. Log in to Zerodha again.")
        if status == 429:
            self.sleep(2)
        problem = f"Zerodha: {error.get('message', 'request failed')} ({status})"
        if 400 <= status < 500 and status != 429:
            raise KiteRefused(problem)
        raise KiteError(problem)

    def _count(self, path, status, started):
        if self.telemetry:
            self.telemetry.request(path, status, (time.perf_counter() - started) * 1000)

    def _data(self, raw: bytes):
        try:
            return json.loads(raw)["data"]
        except (ValueError, KeyError, TypeError):
            raise KiteError("Zerodha sent an unexpected reply")

    def get(self, path, params=None):
        return self._data(self.request("GET", path, params))

    def get_text(self, path) -> str:
        return self.request("GET", path).decode("utf-8", "replace")

    def exchange(self, request_token, api_secret) -> dict:
        checksum = hashlib.sha256(
            (self.api_key + request_token + api_secret).encode()).hexdigest()
        return self._data(self.request("POST", SESSION_PATH, form={
            "api_key": self.api_key, "request_token": request_token, "checksum": checksum}))

    # ----- orders: only these three, and only while Live -----

    def place_order(self, exchange, tradingsymbol, transaction_type, quantity, product, tag,
                    autoslice=False):
        """A market exit with Zerodha's own protection. Returns (order ids, refusal texts).

        Slicing is only for orders above the exchange's freeze limit: Zerodha refuses the
        setting for smaller orders, so it is sent only when asked for."""
        if exchange not in EXIT_EXCHANGES or product not in EXIT_PRODUCTS:
            raise ValueError("Only F&O orders in MIS or NRML can be sent")
        if transaction_type not in ("BUY", "SELL"):
            raise ValueError("Order side must be BUY or SELL")
        if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 1:
            raise ValueError("Quantity must be a whole number above zero")
        if not isinstance(tag, str) or not TAG.fullmatch(tag):
            raise ValueError("Order tag must be letters and numbers, 20 at most")
        if not isinstance(tradingsymbol, str) or not re.fullmatch(r"[A-Za-z0-9&_-]{1,40}", tradingsymbol):
            raise ValueError("Unexpected instrument name")
        form = {"exchange": exchange, "tradingsymbol": tradingsymbol, "transaction_type": transaction_type,
                "order_type": "MARKET", "quantity": str(quantity), "product": product, "validity": "DAY",
                "market_protection": "-1", "tag": tag}
        if autoslice:
            form["autoslice"] = "true"
        data = self._data(self.request("POST", ORDER_PATH, form=form))
        entries = data if isinstance(data, list) else (data.get("children") or [data])
        ids = [str(e["order_id"]) for e in entries if isinstance(e, dict) and e.get("order_id")]
        errors = [str((e.get("error") or {}).get("message", "refused")) for e in entries
                  if isinstance(e, dict) and e.get("error")]
        return ids, errors

    def cancel_order(self, variety, order_id, stopping=False):
        self._data(self.request("DELETE", f"/orders/{variety}/{order_id}", stopping=stopping))

    def delete_gtt(self, trigger_id):
        self._data(self.request("DELETE", f"/gtt/triggers/{trigger_id}"))
