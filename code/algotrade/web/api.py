"""Maps each web address to one action, and checks who may do it."""
import re

from algotrade.auth import qr, totp
from algotrade.auth.users import AuthError, NeedCode
from algotrade.broker.kite_client import KiteError
from algotrade.services.engine import Conflict, NeedsConfirm


class Forbidden(Exception):
    pass


class NeedPassword(Exception):
    pass


# changes that ask for your password again
GUARDED = {"/api/accounts/add", "/api/accounts/remove", "/api/users/add", "/api/users/role",
           "/api/users/remove", "/api/users/reset-code", "/api/settings/exit-limit"}


def _flag(body, name):
    value = body.get(name, False)
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be true or false")
    return value


def _id(body):
    value = body.get("id")
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError("Choose an account")
    return value


def _combo_action(engine, combo_id, action, body):
    if action == "rule":
        engine.update_rule(combo_id, body.get("changes"), body.get("version"),
                           _flag(body, "confirm"))
    elif action == "breakup":
        engine.breakup(combo_id)
    elif action == "entry":
        engine.set_entry(combo_id, body.get("leg"), body.get("price"))
    elif action == "confirm":
        engine.confirm(combo_id, _flag(body, "confirm"))
    else:
        raise LookupError


def _practice(engine, action, body):
    if engine.simulated:                    # pretend controls never touch a real account
        raise LookupError
    if action == "close":
        legs = {leg.key: leg for leg in engine.broker.positions()}
        leg = legs.get(body.get("leg"))
        if leg is None:
            raise ValueError("No such open position")
        size = abs(leg.quantity) // 2 if _flag(body, "half") else abs(leg.quantity)
        size = size or abs(leg.quantity)
        engine.broker.manual_trade(leg.key, size if leg.quantity < 0 else -size)
    elif action == "market":
        engine.broker.moving = _flag(body, "moving")
    elif action == "reset":
        engine.reset_practice()
    else:
        raise LookupError


def _trading(engine, path, body):
    combo = re.fullmatch(r"/api/combo/(\d+)/([a-z]+)", path)
    practice = re.fullmatch(r"/api/practice/([a-z]+)", path)
    if path == "/api/combine":
        return {"id": engine.combine(body.get("legs"), body.get("name"))}
    if combo:                       # rules only: this website has no Exit and no Pause
        _combo_action(engine, int(combo[1]), combo[2], body)
    elif practice:
        _practice(engine, practice[1], body)
    else:
        raise LookupError
    return {"ok": True}


def _holder(app, path, body, session):
    if path == "/api/accounts/add":
        return {"id": app.accounts.add(body.get("label"), body.get("client_id"),
                                       body.get("api_key"), body.get("api_secret"))}
    if path == "/api/accounts/use":
        app.use(None if body.get("id") is None else _id(body))
    elif path == "/api/accounts/login":
        return {"url": app.begin_login(session, _id(body))}
    elif path == "/api/accounts/remove":
        app.remove_account(_id(body))
    elif path == "/api/users/add":
        app.users.create(body.get("name"), body.get("password"), body.get("role"))
    elif path == "/api/users/role":
        app.users.set_role(body.get("name"), body.get("role"))
    elif path == "/api/users/remove":
        app.users.remove(body.get("name"))
    elif path == "/api/users/reset-code":
        app.users.reset_code(body.get("name"))
    elif path == "/api/settings/exit-limit":
        app.set_exit_limit(body.get("limit"), app.users.user(session)["name"])
    else:
        raise LookupError
    return {"ok": True}


def _route(app, path, body, session, device, address):
    """Returns (payload, new session cookie or None)."""
    if path == "/api/login":                 # logins are never created from outside
        token = app.users.login(body.get("name"), body.get("password"), body.get("code"), device,
                                address)
        return {"ok": True, "setup": app.users.pending(token) is not None}, token
    if path == "/api/2fa/start":             # only a freshly checked password gets here
        pending = app.users.pending(session) if session else None
        if not pending:
            raise AuthError("Log in again")
        secret = app.users.start_setup(session)
        return {"key": totp.grouped(secret), "account": f"AlgoTrade ({pending['name']})",
                "qr": qr.matrix(totp.uri(secret, pending["name"]))}, None
    if path == "/api/2fa/confirm":
        return {"recovery": app.users.confirm_setup(session, body.get("code"))}, session
    if path == "/api/logout":
        app.users.logout(session)
        return {"ok": True}, ""
    user = app.users.user(session) if session else None
    if not user:
        raise AuthError("Log in first")
    if user["role"] == "view":
        raise Forbidden("Your login is view only")
    if path.startswith(("/api/accounts/", "/api/users/", "/api/settings/")):
        if user["role"] != "holder":
            raise Forbidden("Only the account holder can do this")
        if path in GUARDED:
            if not body.get("my_password"):
                raise NeedPassword("Type your own password to make this change")
            if not app.users.check_password(session, body["my_password"], address):
                raise NeedPassword("Wrong password")
        return _holder(app, path, body, session), None
    with app.lock:
        if app.engine is None:
            raise ValueError("No account is connected")
        engine = app.engine
        engine.actor, engine.device, engine.address = user["name"], device, address
        try:
            return _trading(engine, path, body), None
        finally:
            engine.actor, engine.device, engine.address = None, "", ""


def post(app, path, body, session, device="", address=""):
    """Returns (status, payload, new session cookie or None)."""
    try:
        if not isinstance(body, dict):
            raise ValueError("Expected a JSON object")
        payload, cookie = _route(app, path, body, session, device, address)
        return 200, payload, cookie
    except NeedCode as error:
        return 401, {"code": "need_code", "error": str(error)}, None
    except NeedPassword as error:
        return 409, {"code": "need_password", "error": str(error)}, None
    except AuthError as error:
        return 401, {"code": "login", "error": str(error)}, None
    except Forbidden as error:
        return 403, {"code": "forbidden", "error": str(error)}, None
    except Conflict as error:
        return 409, {"code": "conflict", "error": str(error)}, None
    except NeedsConfirm as error:
        return 409, {"code": "needs_confirm", "error": str(error)}, None
    except (ValueError, KiteError) as error:
        return 400, {"code": "invalid", "error": str(error)}, None
    except LookupError:
        return 404, {"code": "not_found", "error": "Unknown address"}, None
