"""A small web server. It listens on this computer only; on a cloud server the
HTTPS server in front of it passes requests on."""
import json
import mimetypes
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

from algotrade import config
from algotrade.web import api

MAX_BODY = 64 * 1024
COOKIE = "at_session"
COOKIE_SECONDS = 30 * 86400          # the server decides when a login really ends
TYPES = {".js": "text/javascript", ".css": "text/css", ".html": "text/html",
         ".svg": "image/svg+xml"}


def _reject_constant(value):
    raise ValueError(f"{value} is not a number")


class Handler(BaseHTTPRequestHandler):
    app = None
    domain = ""                # set on a cloud server
    timeout = 30               # a silent connection is closed

    def log_message(self, *args):      # addresses can hold login codes: never print them
        pass

    def _headers(self, status, extra):
        self.send_response(status)
        for name, value in extra:
            self.send_header(name, value)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' "
                                                    "'unsafe-inline'; frame-ancestors 'none'")
        if self.domain:
            self.send_header("Strict-Transport-Security", "max-age=31536000")
        self.end_headers()

    def _send(self, status, data: bytes, content_type: str, extra=()):
        self._headers(status, [("Content-Type", f"{content_type}; charset=utf-8"),
                               ("Content-Length", str(len(data))), *extra])
        self.wfile.write(data)

    def _json(self, status, payload, extra=()):
        self._send(status, json.dumps(payload).encode(), "application/json", extra)

    def _redirect(self, status, target):
        self._headers(status, [("Location", target), ("Content-Length", "0")])

    def _right_name(self) -> bool:
        """Answers only to its own address, so other names pointing here get nothing."""
        host = (self.headers.get("Host") or "").lower()
        if self.domain:
            return host == self.domain
        port = self.server.server_address[1]
        return host in (f"127.0.0.1:{port}", f"localhost:{port}")

    def _address(self) -> str:
        """Where the visitor is. Only the last entry is added by our HTTPS server."""
        if not self.domain:
            return ""
        forwarded = self.headers.get("X-Forwarded-For", "").split(",")[-1].strip()
        return forwarded[:45] or self.client_address[0]

    def _session(self):
        try:
            cookie = SimpleCookie(self.headers.get("Cookie", "")).get(COOKIE)
        except CookieError:
            return None
        return cookie.value if cookie else None

    def _user(self):
        token = self._session()
        return self.app.users.user(token) if token else None

    def do_GET(self):
        if not self._right_name():
            return self._json(403, {"error": "This website opens only at its own address"})
        parts = urlsplit(self.path)
        path = unquote(parts.path)
        if path == "/" and not self.domain and self.headers["Host"].startswith("localhost"):
            # Zerodha returns to 127.0.0.1, so the website login must live there too.
            return self._redirect(302, f"http://127.0.0.1:{self.server.server_address[1]}/")
        if path == "/api/session":
            token = self._session()
            return self._json(200, {"has_users": not self.app.users.needs_setup(),
                                    "user": self._user(),
                                    "setup": bool(token and self.app.users.pending(token))})
        if path == "/api/state":
            user = self._user()
            if not user:
                return self._json(401, {"error": "Log in first"})
            return self._json(200, self.app.state(user))
        if path == "/api/diagnostics":
            if not self._user():
                return self._json(401, {"error": "Log in first"})
            return self._json(200, self.app.diagnostics())
        if path == "/zerodha/callback":
            user = self._user()
            if user and user["role"] == "holder":
                token = parse_qs(parts.query).get("request_token", [""])[0]
                self.app.finish_login(self._session(), token)
            return self._redirect(303, "/#accounts")
        root = config.FRONTEND_DIR.resolve()
        target = (root / ("index.html" if path == "/" else path.lstrip("/"))).resolve()
        if not target.is_relative_to(root) or not target.is_file():
            return self._json(404, {"error": "Not found"})
        kind = TYPES.get(target.suffix) or mimetypes.guess_type(target.name)[0] \
            or "application/octet-stream"
        self._send(200, target.read_bytes(), kind)

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if not 0 <= length <= MAX_BODY:
            return self._json(400, {"error": "Request too large"})
        raw = self.rfile.read(length)
        # A page from another website cannot add this header without permission.
        if not self._right_name() or self.headers.get("X-AlgoTrade") != "1":
            return self._json(403, {"error": "Not allowed"})
        try:
            body = json.loads(raw or b"{}", parse_constant=_reject_constant)
        except ValueError:
            return self._json(400, {"code": "invalid", "error": "Bad request data"})
        status, payload, session = api.post(
            self.app, urlsplit(self.path).path, body, self._session(),
            self.headers.get("User-Agent", ""), self._address())
        extra = []
        if session is not None:
            age = COOKIE_SECONDS if session else 0
            extra.append(("Set-Cookie",
                          f"{COOKIE}={session}; HttpOnly; SameSite=Lax; Path=/; Max-Age={age}"
                          + ("; Secure" if self.domain else "")))
        self._json(status, payload, extra)


def make_server(app, port: int = config.PORT, domain: str = "") -> ThreadingHTTPServer:
    handler = type("BoundHandler", (Handler,), {"app": app, "domain": domain.lower()})
    return ThreadingHTTPServer((config.HOST, port), handler)
