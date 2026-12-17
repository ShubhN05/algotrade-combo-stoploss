"""The pages of the website, checked without a browser."""
import re
from pathlib import Path

from algotrade import config

SCRIPTS = Path(__file__).resolve().parent.parent / "frontend" / "js"


def test_there_is_no_market_page():
    assert not (SCRIPTS / "pages" / "market.js").exists()
    main = (SCRIPTS / "main.js").read_text(encoding="utf-8")
    assert "marketPage" not in main and '"Market"' not in main


def test_only_the_indices_in_the_top_bar_are_followed():
    assert config.INDICES == ("NSE:NIFTY 50", "BSE:SENSEX", "NSE:INDIA VIX")


def test_a_narrow_window_does_not_hide_an_index():
    style = (SCRIPTS.parent / "css" / "layout.css").read_text(encoding="utf-8")
    ticker = next(line for line in style.splitlines() if line.startswith(".ticker "))
    assert "flex-wrap: wrap" in ticker
    bar = next(line for line in style.splitlines() if line.startswith(".topbar "))
    assert "flex-wrap: wrap" in bar and "flex: 1 1 " in ticker   # buttons move down, prices stay


def test_every_import_points_to_something_that_exists():
    for script in SCRIPTS.rglob("*.js"):
        text = script.read_text(encoding="utf-8")
        for names, target in re.findall(r'import \{([^}]*)\} from "(\.[^"]+)"', text):
            source = (script.parent / target).resolve()
            assert source.is_file(), f"{script.name} imports missing {target}"
            offered = source.read_text(encoding="utf-8")
            for name in filter(None, (n.strip() for n in names.split(","))):
                assert re.search(rf"export (?:async )?(?:function|const|let) {name}\b", offered), \
                    f"{script.name}: {name} is not exported by {target}"


def test_every_icon_that_is_asked_for_is_drawn():
    drawn = set(re.findall(r"^  (\w+): \"M", (SCRIPTS / "icons.js").read_text(encoding="utf-8"), re.M))
    auth = (SCRIPTS / "pages" / "auth.js").read_text(encoding="utf-8")
    listed = auth[auth.index("const FEATURES"):auth.index("];")]       # the login page chips
    wanted = set(re.findall(r'\["(\w+)", "[A-Z]', listed))
    for script in SCRIPTS.rglob("*.js"):
        wanted |= set(re.findall(r'icon\("(\w+)"', script.read_text(encoding="utf-8")))
    assert wanted and wanted <= drawn, wanted - drawn
