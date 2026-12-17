"""Holds the website users, saved accounts and the one data source now in use."""
import threading
import time
from pathlib import Path

from algotrade import config
from algotrade.core.day import day_start
from algotrade.auth.users import UserStore
from algotrade.broker.kite_client import KiteClient, KiteError, SessionExpired
from algotrade.broker.practice import PracticeBroker
from algotrade.broker.zerodha import ZerodhaBroker
from algotrade.services.engine import Engine
from algotrade.services.mode import ModeSwitch
from algotrade.storage.accounts import AccountStore
from algotrade.storage.database import Repository
from algotrade.storage.vault import Vault

LOGIN_WINDOW_SECONDS = 600
RETRY_SECONDS = 30            # trying again when Zerodha could not be reached at the start


class Application:
    def __init__(self, data_dir, client_factory=KiteClient, broker_factory=ZerodhaBroker,
                 practice_factory=PracticeBroker, clock=time.time, demo=False, key_file=None,
                 can_be_live=None):
        self.demo = demo             # made-up data, only for development and tests
        self.data = Path(data_dir)
        self.client_factory, self.broker_factory = client_factory, broker_factory
        self.practice_factory, self.clock = practice_factory, clock
        vault = Vault(key_file or self.data / "vault.key")
        # Live is only possible on the cloud server (it has a web name): never on a copy on a PC.
        self.mode = ModeSwitch(self.data / "mode.json",
                               bool(config.DOMAIN) if can_be_live is None else can_be_live)
        self.users = UserStore(self.data / "auth.db", clock=clock, vault=vault)
        self.accounts = AccountStore(self.data / "accounts.db", vault)
        self.lock = threading.RLock()
        self.engine = None
        self.problem = ""            # why there is no data source
        self.notice = ""             # result of the last Zerodha login
        self.loop_ms = None          # time one round of the rules takes
        self.retry_at = None         # when to try Zerodha again after a failed start
        self._pending = {}           # website session -> (account id, started)

    # ----- choosing the data source -----

    def start(self):
        with self.lock:
            active = self.accounts.active()
            if active is None:
                self._open_default()
            else:
                self._connect(active)

    def _close_source(self):
        if self.engine:
            stop = getattr(self.engine.broker, "stop", None)
            if stop:
                stop()
            self.engine.repo.close()
        self.engine, self.problem, self.retry_at = None, "", None

    def _open_default(self):
        """No account chosen: show nothing at all, never invented prices."""
        self._close_source()
        if self.demo:
            self.engine = Engine(self.practice_factory(), Repository(self.data / "practice.db"))
        else:
            self.problem = "No Zerodha account is connected. Add one on the Accounts page."

    def _connect(self, account_id):
        self._close_source()
        broker = None
        try:
            token = self.accounts.token(account_id)
            if not token:
                self.problem = "Log in to Zerodha to see this account."
                return
            account = self.accounts.get(account_id)
            client = self.client_factory(account["api_key"], token)
            client.may_send = lambda: self.mode.get() == "live"      # asked before every order
            broker = self.broker_factory(client)
            broker.start()
            self.engine = Engine(broker, Repository(self.data / f"account_{account['client_id']}.db"),
                                 enforce_hours=True, mode=self.mode.get)
        except SessionExpired as error:
            self.accounts.save_token(account_id, None)
            self.problem = str(error)
        except (KiteError, ValueError, KeyError) as error:
            self.problem = f"Could not read the account: {error}"
            self.retry_at = self.clock() + RETRY_SECONDS
        if self.engine is None and broker is not None:
            broker.stop()

    def use(self, account_id):
        """None means no account."""
        with self.lock:
            self.accounts.set_active(account_id)
            self.start()

    def set_exit_limit(self, value, who):
        with self.lock:
            if self.engine is None:
                raise ValueError("Connect a Zerodha account first")
            self.engine.set_exit_limit(value, who)

    def remove_account(self, account_id):
        with self.lock:
            was_active = self.accounts.active() == account_id
            self.accounts.remove(account_id)
            if was_active:
                self._open_default()

    # ----- Zerodha login -----

    def begin_login(self, session, account_id) -> str:
        with self.lock:
            account = self.accounts.get(account_id)
            self._pending = {session: (account_id, self.clock())}
            return self.client_factory(account["api_key"]).login_url()

    def finish_login(self, session, request_token):
        """Called when Zerodha sends the browser back. Sets `notice` either way."""
        with self.lock:
            pending = self._pending.pop(session, None)
            try:
                if not pending or self.clock() - pending[1] > LOGIN_WINDOW_SECONDS:
                    raise ValueError("Start the Zerodha login from the Accounts page.")
                if not request_token:
                    raise ValueError("Zerodha did not complete the login.")
                account = self.accounts.get(pending[0])
                data = self.client_factory(account["api_key"]).exchange(
                    request_token, account["api_secret"])
                logged_in = str(data.get("user_id", "")).upper()
                if logged_in != account["client_id"]:
                    raise ValueError(f"You logged in as {logged_in}, but this account is saved "
                                     f"for {account['client_id']}.")
                self.accounts.save_token(account["id"], data["access_token"])
                self.accounts.set_active(account["id"])
                self._connect(account["id"])
                self.notice = self.problem or f"Connected to {account['label']}."
            except (KiteError, ValueError, KeyError) as error:
                self.notice = f"Zerodha login failed: {error}"

    # ----- running and showing -----

    def step(self):
        with self.lock:
            if self.engine is None and self.retry_at and self.clock() >= self.retry_at:
                active = self.accounts.active()
                self.retry_at = None
                if active is not None:
                    self._connect(active)
            if self.engine:
                started = time.perf_counter()
                self.engine.step()
                self.loop_ms = (time.perf_counter() - started) * 1000

    def _source(self):
        active = self.accounts.active()
        if active is None:
            return ({"kind": "practice", "label": "Made-up demo"} if self.demo
                    else {"kind": "none", "label": "No account"})
        account = next(a for a in self.accounts.list() if a["id"] == active)
        return {"kind": "zerodha", **account}

    def state(self, user) -> dict:
        with self.lock:
            source = self._source()
            if self.engine:
                result = {**self.engine.state(), "connected": True}
            else:
                result = {"mode": "NOT CONNECTED", "simulated": True, "connected": False,
                          "window": "closed", "now": self.clock(),
                          "health": {"ok": False, "text": self.problem, "at": None},
                          "total": None, "booked": None, "unbooked": None, "closed_today": [],
                          "positions": [], "holdings": [], "combos": [],
                          "indices": [], "activity": [], "alerts": [],
                          "defaults": {"buffer": config.DEFAULT_BUFFER_SECONDS,
                                       "opening_wait": config.OPENING_WAIT_SECONDS},
                          "exit_limit": config.DEFAULT_EXIT_LIMIT, "exit_orders_today": 0}
            result.update(me=user, source=source, demo=self.demo)
            # Everyone sees today only; older days and internet addresses stay on the server.
            signins = [{k: v for k, v in event.items() if k != "address"}
                       for event in self.users.events(500, since=day_start(self.clock()))]
            result["activity"] = sorted(
                result["activity"] + [{"ts": e["ts"], "text": f"{e['name']}: {e['text']}",
                                       "who": e["name"], "device": e["device"]} for e in signins],
                key=lambda row: row["ts"], reverse=True)
            if user["role"] == "holder":
                result.update(accounts=self.accounts.list(), users=self.users.list(),
                              events=signins[:30], notice=self.notice)
            return result

    def diagnostics(self) -> dict:
        with self.lock:
            stats = getattr(self.engine.broker, "stats", None) if self.engine else None
            return {"now": self.clock(), "zerodha": stats() if stats else None,
                    "rules_loop_ms": None if self.loop_ms is None else round(self.loop_ms, 1),
                    "rules_every_ms": round(config.ENGINE_INTERVAL_SECONDS * 1000)}

    def close(self):
        with self.lock:
            self._close_source()
            self.users.close()
            self.accounts.close()
