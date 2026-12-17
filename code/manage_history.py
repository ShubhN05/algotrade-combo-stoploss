"""Print the saved history as a CSV file (Excel opens it). Only someone with the server can run this.

    sudo algotrade-history > today.csv                        today
    sudo algotrade-history 2026-12-09 > day.csv               one day
    sudo algotrade-history 2026-12-01 2026-12-31 > month.csv  from, to
"""
import sys
from datetime import datetime

from algotrade import config
from algotrade.core.day import IST
from algotrade.services.history import write_csv


def main(arguments):
    first = arguments[0] if arguments else datetime.now(IST).strftime("%Y-%m-%d")
    last = arguments[1] if len(arguments) > 1 else first
    try:
        count = write_csv(config.DATA_DIR, first, last, sys.stdout)
    except ValueError:
        sys.exit("Give dates like 2026-12-09, for example:  sudo algotrade-history 2026-12-01 2026-12-09")
    print(f"{count} line(s), {first} to {last}", file=sys.stderr)


if __name__ == "__main__":
    main(sys.argv[1:])
