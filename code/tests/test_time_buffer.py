"""Time buffer: the P&L must stay past the stoploss or target for this many seconds."""
import pytest

from test_alerts import Clock, Site

# Sold 65 at 182. At 260 the P&L is -5,070; at 182 it is 0; at 100 it is +5,330.
LOSS, FLAT, GAIN = 260.0, 182.0, 100.0


@pytest.fixture
def site(tmp_path):
    made = []

    def start(*when):
        made.append(Site(tmp_path / "a.db", Clock(*(when or (2026, 12, 4, 11, 0)))))
        made[-1].push(FLAT)
        return made[-1]

    yield start
    for item in made:
        item.engine.repo.close()


def card(s, combo):
    return next(c for c in s.engine.state()["combos"] if c["id"] == combo)


def test_zero_fires_at_the_first_price_past_the_level(site):
    s = site()
    combo = s.armed(stoploss=-2000, buffer=0)
    s.push(LOSS)
    assert card(s, combo)["status"] == "triggered"


def test_three_seconds_means_three_seconds_past_the_level(site):
    s = site()
    combo = s.armed(stoploss=-2000, buffer=3)
    s.push(LOSS)
    s.push(LOSS, after=2.9)
    assert card(s, combo)["status"] == "counting"
    assert card(s, combo)["held"] == pytest.approx(2.9, abs=0.01)
    s.push(LOSS, after=0.11)
    assert card(s, combo)["status"] == "triggered"
    assert "after 3 s" in s.alerts("fired")[0]["text"]


def test_a_new_combo_starts_with_a_one_second_buffer(site):
    s = site()
    combo = s.engine.combine(["NFO:NIFTY26DEC25000CE:NRML"])
    assert card(s, combo)["settings"]["buffer"] == 1


@pytest.mark.parametrize("seconds", [0.5, 1.5, 2.5])
def test_a_buffer_with_a_decimal_means_those_exact_seconds(site, seconds):
    s = site()
    combo = s.armed(stoploss=-2000, buffer=seconds)
    s.push(LOSS)
    s.push(LOSS, after=seconds - 0.1)
    assert card(s, combo)["status"] == "counting"
    s.push(LOSS, after=0.11)
    assert card(s, combo)["status"] == "triggered"
    assert f"after {seconds:g} s" in s.alerts("fired")[0]["text"]


def test_going_back_inside_starts_the_time_again(site):
    s = site()
    combo = s.armed(stoploss=-2000, buffer=3)
    s.push(LOSS)
    s.push(LOSS, after=2)
    s.push(FLAT, after=0.5)
    s.push(LOSS, after=0.5)
    s.push(LOSS, after=2.5)
    assert card(s, combo)["status"] == "counting"
    s.push(LOSS, after=0.6)
    assert card(s, combo)["status"] == "triggered"


def test_a_price_that_does_not_move_is_still_past_the_level(site):
    s = site()
    combo = s.armed(stoploss=-2000, buffer=3)
    s.push(LOSS)
    s.clock.now += 3.1                      # no new price at all
    s.engine.step()
    assert card(s, combo)["status"] == "triggered"


def test_jumping_from_stoploss_to_target_starts_again(site):
    s = site()
    combo = s.armed(stoploss=-2000, target=2000, buffer=3)
    s.push(LOSS)
    s.push(GAIN, after=2)
    s.push(GAIN, after=2)
    assert card(s, combo)["status"] == "counting"
    s.push(GAIN, after=1.1)
    assert card(s, combo)["status"] == "triggered"
    assert "target" in s.alerts("fired")[0]["text"]


def test_lost_prices_start_the_time_again(site):
    s = site()
    combo = s.armed(stoploss=-2000, buffer=8)
    s.push(LOSS)
    s.cut()
    s.down = False
    s.push(LOSS)
    s.push(LOSS, after=3)
    assert card(s, combo)["status"] == "counting"


def test_nothing_fires_in_the_first_fifteen_seconds_of_the_day(site):
    s = site(2026, 12, 4, 9, 15, 5)
    combo = s.armed(stoploss=-2000, buffer=0)
    s.push(LOSS)
    assert card(s, combo)["status"] == "watching"
    s.clock.set(2026, 12, 4, 9, 15, 16)
    s.push(LOSS)
    assert card(s, combo)["status"] == "triggered"


def test_only_sensible_values_are_accepted(site):
    s = site()
    combo = s.armed(stoploss=-2000, buffer=0.5)
    for bad in ({"buffer": -1}, {"buffer": 601}, {"buffer": "2"}, {"buffer": True},
                {"buffer": None}, {"ticks": 3}, {"emergency": -9000}):
        with pytest.raises(ValueError):
            s.engine.update_rule(combo, bad, card(s, combo)["version"])
    assert card(s, combo)["settings"] == {"stoploss": -2000, "target": None, "buffer": 0.5}
    assert s.engine.state()["defaults"]["buffer"] == 1


def test_combos_saved_with_ticks_and_emergency_still_open(site):
    s = site()
    combo = s.engine.combine(["NFO:NIFTY26DEC25000CE:NRML"])
    s.engine.combos[combo]["settings"] = {"stoploss": -2000, "target": None, "ticks": 5,
                                          "price_choice": "exit", "emergency": -9000}
    s.engine.repo.save_combo(combo, s.engine.combos[combo])
    s.engine.repo.close()
    s.start()
    assert card(s, combo)["settings"] == {"stoploss": -2000, "target": None, "buffer": 1}
