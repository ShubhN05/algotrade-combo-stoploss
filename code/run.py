"""Start AlgoTrade:  py -3.12 run.py

Options: --no-browser, --reset-login (forget website users), --port N, --data FOLDER,
         --demo (made-up data, for development only)
"""
import argparse
import sys
import threading
import time
import traceback
import webbrowser

from algotrade import config
from algotrade.awake import allow_sleep, keep_awake
from manage_mode import describe
from algotrade.services.workspace import Application
from algotrade.storage.backup import keep_backing_up
from algotrade.web.server import make_server


def keep_stepping(app):
    while True:
        try:
            app.step()
        except Exception:                       # one bad round must not stop the rules
            traceback.print_exc()
        time.sleep(config.ENGINE_INTERVAL_SECONDS)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--reset-login", action="store_true")
    parser.add_argument("--port", type=int, default=config.PORT)
    parser.add_argument("--data", default=str(config.DATA_DIR))
    parser.add_argument("--demo", action="store_true")
    options = parser.parse_args()

    app = Application(options.data, demo=options.demo, key_file=config.KEY_FILE)
    if options.reset_login:
        app.users.reset()
        print("Website users removed. Create a new one with: py -3.12 manage_users.py add")
    try:
        server = make_server(app, options.port, config.DOMAIN)
    except OSError as error:
        sys.exit(f"Port {options.port} is busy. Is AlgoTrade already running? ({error})")
    app.start()
    threading.Thread(target=keep_stepping, args=(app,), daemon=True).start()
    if config.BACKUP_DIR:
        threading.Thread(target=keep_backing_up, args=(options.data, config.BACKUP_DIR),
                         daemon=True).start()
    if config.DOMAIN:                            # a cloud server: no browser, never sleeps
        print(f"AlgoTrade: https://{config.DOMAIN}", flush=True)
        print(describe(app.mode.get()), flush=True)
    else:
        address = f"http://{config.HOST}:{options.port}"
        print(f"AlgoTrade: {address}   (Ctrl+C to stop)")
        print(describe(app.mode.get()))
        if keep_awake():     # from this thread, which lives as long as the website
            print("Keeping this PC awake while AlgoTrade runs. Keep the charger plugged in.", flush=True)
        else:
            print("Could not keep this PC awake: set Windows not to sleep.", flush=True)
        if not options.no_browser:
            webbrowser.open(address)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        allow_sleep()
        server.server_close()


if __name__ == "__main__":
    main()
