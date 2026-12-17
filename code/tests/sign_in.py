"""Test helper: create a phone code the way an authenticator app would."""
import time

from algotrade.auth import totp


def code(secret, now=None):
    return totp.code_at(secret, totp.step_at(time.time() if now is None else now))


def enrol(store, name, password, now=None):
    """First login: set up the phone code. Returns (session token, secret, recovery codes)."""
    token = store.login(name, password)
    secret = store.start_setup(token)
    recovery = store.confirm_setup(token, code(secret, now))
    return token, secret, recovery
