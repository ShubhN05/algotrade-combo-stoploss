"""Zerodha's documents: one slicing request makes at most 10 slices. An exit that needs more must still close.

The documents do not say what happens beyond 10: the request may be refused, or only the first 10 slices
may be made. Both are tried here. Time is virtual (it moves when the website waits for Zerodha).
"""
import pytest

from stress.kit import KEY, LOT, StressSite, safety


@pytest.fixture
def make(tmp_path):
    sites = []

    def build(**options):
        sites.append(StressSite(tmp_path / f"{len(sites)}.db", **options))
        return sites[-1]

    yield build
    for site in sites:
        site.close()


def run_exit(s, seconds=120):
    start = dict(s.held())
    combo = s.combo(keys=(KEY,))
    s.fire()
    s.run(seconds)
    return combo, start


def test_a_request_refused_for_too_many_slices_is_sent_smaller_and_the_exit_closes(make):
    s = make(lots=301)                                   # 301 lots at 30 lots a slice = 11 slices
    s.fake.over_limit = "refuse"
    combo, start = run_exit(s)
    assert s.status(combo) == "closed" and s.held()[KEY] == 0
    safety(s, start, _Quiet())


def test_a_very_big_exit_is_halved_until_zerodha_takes_it(make):
    s = make(lots=1000)                                  # 34 slices at 30 lots
    s.fake.over_limit = "refuse"
    combo, start = run_exit(s)
    assert s.status(combo) == "closed" and s.held()[KEY] == 0
    assert len(s.fake.order_requests) <= 12, f"{len(s.fake.order_requests)} requests"


def test_when_zerodha_only_makes_the_first_10_slices_the_rest_is_sent_again(make):
    s = make(lots=500)                                   # 17 slices: 10 now, 7 on the next send
    s.fake.over_limit = "cut"
    combo, start = run_exit(s)
    assert s.status(combo) == "closed" and s.held()[KEY] == 0


def test_301_lots_when_zerodha_makes_only_10_slices_leaves_one_lot_that_is_sent_plain(make):
    s = make(lots=301)
    s.fake.over_limit = "cut"
    combo, start = run_exit(s)
    assert s.status(combo) == "closed" and s.held()[KEY] == 0


def test_a_leg_that_keeps_closing_in_pieces_is_not_stopped_after_three_sends(make):
    s = make(lots=100, freeze=LOT)                       # 1 lot a slice: 10 lots per request, 10 requests
    s.fake.over_limit = "cut"
    combo, start = run_exit(s, 240)
    assert s.status(combo) == "closed" and s.held()[KEY] == 0
    assert len([r for r in s.fake.order_requests if r[2]]) >= 10


def test_what_is_left_after_part_fills_is_sent_as_one_plain_order(make):
    s = make(lots=100)
    s.fake.behaviour, s.fake.partial = "partial", LOT * 29     # each slice leaves one lot waiting
    start = dict(s.held())
    combo = s.combo(keys=(KEY,))
    s.fire()
    s.fake.behaviour = "fill"
    s.run(120)
    assert s.status(combo) == "closed" and s.held()[KEY] == 0


def test_a_refusal_that_never_goes_away_still_stops_after_a_few_requests(make):
    s = make(lots=500)
    original = s.fake._place

    def never_sliced(form):
        if form.get("autoslice") == "true" or int(form["quantity"]) <= s.fake.freeze:
            return 400, {"status": "error", "message": "Order refused", "error_type": "InputException"}
        return original(form)

    s.fake._place = never_sliced
    combo, start = run_exit(s, 120)
    assert s.status(combo) == "exit incomplete"
    assert len(s.fake.log) < 400
    assert len([1 for _, m, p in s.fake.log if m == "POST" and p == "/orders/regular"]) <= 20
    safety(s, start, _Quiet())


class _Quiet:
    """safety() takes a scenario recorder; here a failure must stop the test."""

    def expect(self, condition, text):
        assert condition, text

    def note(self, text):
        pass

    def metric(self, *args):
        pass
