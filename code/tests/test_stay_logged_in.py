"""Nothing logs an open page out: no idle logout, however long nobody touches it."""
from datetime import datetime, timedelta, timezone

import pytest

from algotrade.services.workspace import Application
from sign_in import enrol

IST = timezone(timedelta(hours=5, minutes=30))
PASSWORD = "correct-horse-battery"


class Clock:
    now = datetime(2026, 12, 4, 9, 0, tzinfo=IST).timestamp()

    def __call__(self):
        return self.now


@pytest.fixture
def site(tmp_path):
    clock = Clock()
    app = Application(tmp_path, clock=clock)
    app.users.setup("owner", PASSWORD)
    yield app, clock, enrol(app.users, "owner", PASSWORD, clock.now)[0]
    app.close()


def test_an_untouched_open_page_stays_logged_in_for_days(site):
    app, clock, token = site
    for _ in range(24 * 8):              # nights and a weekend, the page only asking for prices
        clock.now += 3600
        assert app.users.user(token)


def test_a_page_closed_for_more_than_twelve_hours_must_log_in_again(site):
    app, clock, token = site
    clock.now += 12 * 3600 + 1
    assert app.users.user(token) is None
