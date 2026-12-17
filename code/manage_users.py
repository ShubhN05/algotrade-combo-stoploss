"""Create and manage website logins, from this computer only.

    py -3.12 manage_users.py add          new login (the first one is the account holder)
    py -3.12 manage_users.py list
    py -3.12 manage_users.py password     change a password
    py -3.12 manage_users.py role         view only or full control
    py -3.12 manage_users.py remove
    py -3.12 manage_users.py reset-code   lost phone: set up a new code at next login

Passwords are typed hidden and saved only as a scrambled (hashed) value.
"""
import getpass
import sys

from algotrade import config
from algotrade.auth.users import UserStore
from algotrade.storage.vault import Vault

ROLE_NAMES = {"holder": "Account holder", "full": "Full control", "view": "View only"}
ROLE_CHOICES = {"1": "view", "2": "full"}


def _password(secret):
    first = secret("Password (12 or more characters, nothing shows while typing): ")
    if first != secret("Type it again: "):
        raise ValueError("The two passwords are different. Nothing was changed.")
    return first


def _role(ask):
    choice = ask("What can this person do?  1 = view only,  2 = full control : ").strip()
    if choice not in ROLE_CHOICES:
        raise ValueError("Type 1 or 2. Nothing was changed.")
    return ROLE_CHOICES[choice]


def add(store, ask, secret, say):
    first = store.needs_setup()
    if first:
        say("This is the first login, so it becomes the account holder.")
    name = ask("Login ID: ").strip()
    if first:
        store.setup(name, _password(secret))
    else:
        role = _role(ask)
        store.create(name, _password(secret), role)
    say(f"Done. {name} can now log in and will set up a phone code the first time.")


def password(store, ask, secret, say):
    name = ask("Login ID: ").strip()
    store.set_password(name, _password(secret))
    say(f"Password changed for {name}.")


def role(store, ask, secret, say):
    name = ask("Login ID: ").strip()
    store.set_role(name, _role(ask))
    say(f"Changed {name}.")


def remove(store, ask, secret, say):
    name = ask("Login ID to remove: ").strip()
    store.remove(name)
    say(f"Removed {name}.")


def reset_code(store, ask, secret, say):
    name = ask("Login ID whose phone code should be reset: ").strip()
    store.reset_code(name)
    say(f"Done. {name} sets up a new phone code at the next login.")


def show(store, ask, secret, say):
    users = store.list()
    if not users:
        say("No logins yet.")
    for user in users:
        say(f"{user['name']:<30} {ROLE_NAMES[user['role']]:<16} "
            f"phone code {'on' if user['code'] else 'not set up yet'}")


def _guard(command):
    def run(store, ask, secret, say):
        try:
            command(store, ask, secret, say)
        except ValueError as error:
            say(str(error))
    return run


COMMANDS = {name: _guard(function) for name, function in
            (("add", add), ("list", show), ("password", password),
             ("role", role), ("remove", remove), ("reset-code", reset_code))}


def main(arguments):
    store = UserStore(config.DATA_DIR / "auth.db",
                      vault=Vault(config.KEY_FILE or config.DATA_DIR / "vault.key"))
    command = arguments[0] if arguments else ""
    if command not in COMMANDS:
        print("AlgoTrade logins:", ", ".join(COMMANDS))
        command = input("What do you want to do? ").strip()
    if command in COMMANDS:
        COMMANDS[command](store, input, getpass.getpass, print)
    else:
        print("Unknown choice.")
    store.close()


if __name__ == "__main__":
    main(sys.argv[1:])
