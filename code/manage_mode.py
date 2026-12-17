"""Show or change what the website may do. Only someone with the server can run this.

    algotrade-mode                 show the mode
    algotrade-mode readonly        rules only record what they would do (stops sending at once)
    algotrade-mode practice        pretend exits on your real positions: nothing is sent
    algotrade-mode live            REAL exit orders (daily limit: Settings page)
"""
import sys

from algotrade import config
from algotrade.services.mode import ModeSwitch

WORDS = {
    "readonly": "READ ONLY. Rules only record what they would do. No order is sent.",
    "practice": "PRACTICE. Rules pretend to exit. No order is sent.",
    "live": "LIVE. When a stoploss or target is reached the website sends REAL exit orders to Zerodha.",
}


def describe(mode) -> str:
    return f"Mode: {WORDS[mode]}"


def main(arguments, switch, ask, say):
    command = arguments[0] if arguments else ""
    try:
        if command in ("readonly", "practice"):
            switch.set(command)
        elif command == "live":
            if not switch.can_be_live:
                say("Live is only possible on the cloud server. Nothing was changed.")
                return
            say("This makes the website send REAL exit orders, with no limit on lots.")
            if ask("Type LIVE to confirm: ").strip() != "LIVE":
                say("Nothing was changed.")
                return
            switch.set("live")
        elif command:
            say("Use: readonly, practice or live. Nothing was changed.")
            return
    except ValueError as error:
        say(f"{error}. Nothing was changed.")
        return
    say(describe(switch.get()))


if __name__ == "__main__":
    main(sys.argv[1:], ModeSwitch(config.DATA_DIR / "mode.json", can_be_live=bool(config.DOMAIN)),
         input, print)
