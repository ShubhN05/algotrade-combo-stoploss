"""A WebSocket that answers with heartbeats but sends no prices while the market trades is reconnected."""
import pytest

from test_alerts import Clock, Site


@pytest.fixture
def site(tmp_path):
    made = []

    def start(*when):
        made.append(Site(tmp_path / "a.db", Clock(*(when or (2026, 12, 4, 11, 0)))))
        return made[-1]

    yield start
    for item in made:
        item.engine.repo.close()


def beats(s, seconds, price=True):
    """Each second Zerodha sends its small heartbeat, and prices too if `price`."""
    for _ in range(seconds):
        s.clock.now += 1
        s.broker.telemetry.feed_connected() if not s.broker.telemetry.connected_since else None
        s.broker.telemetry.feed_message(1)
        if price:
            s.push(190.0, after=0)
        else:
            s.broker.run_once()


def test_heartbeats_without_prices_for_ten_seconds_make_it_reconnect(site):
    s = site()
    s.broker.feed.tokens.add(111)
    beats(s, 3)
    beats(s, 12, price=False)
    assert s.broker.feed.reconnects == ["heartbeats but no prices"]


def test_it_does_not_reconnect_while_prices_arrive(site):
    s = site()
    s.broker.feed.tokens.add(111)
    beats(s, 40)
    assert s.broker.feed.reconnects == []


def test_it_does_not_cut_the_connection_again_and_again(site):
    s = site()
    s.broker.feed.tokens.add(111)
    beats(s, 3)
    beats(s, 25, price=False)
    assert len(s.broker.feed.reconnects) == 1            # once, then a pause of 30 seconds
    beats(s, 30, price=False)
    assert len(s.broker.feed.reconnects) == 2


def test_after_the_close_a_quiet_feed_is_left_alone(site):
    s = site(2026, 12, 4, 16, 0)
    s.broker.feed.tokens.add(111)
    beats(s, 60, price=False)
    assert s.broker.feed.reconnects == []


def test_no_heartbeat_at_all_is_the_feeds_own_job(site):
    s = site()
    s.broker.feed.tokens.add(111)
    for _ in range(30):
        s.clock.now += 1
        s.broker.run_once()
    assert s.broker.feed.reconnects == []                # the feed thread reconnects on silence by itself
