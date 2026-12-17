"""The only order requests that can ever leave this website, and when they are allowed."""
import json
import socket
import urllib.parse

import pytest

from algotrade.broker import kite_client
from algotrade.broker.kite_client import KiteClient, KiteError, KiteRefused, OrdersBlocked


class Wire:
    """Stands in for the network and remembers what was sent."""

    def __init__(self, status=200, data=None):
        self.status, self.data, self.sent = status, data, []

    def __call__(self, method, url, headers, body):
        self.sent.append((method, url.split("api.kite.trade", 1)[1],
                          dict(urllib.parse.parse_qsl(body.decode())) if body else None))
        payload = self.data if self.data is not None else {"status": "success", "data": {"order_id": "151"}}
        return self.status, json.dumps(payload).encode()


def client(wire, allowed=False):
    return KiteClient("key", "token", transport=wire, sleep=lambda s: None, may_send=lambda: allowed)


def place(kite, **changes):
    fields = dict(exchange="NFO", tradingsymbol="NIFTY26DEC25000CE", transaction_type="BUY",
                  quantity=65, product="NRML", tag="AT1a2b3c4d001")
    return kite.place_order(**{**fields, **changes})


# ----- nothing is sent unless the mode allows it -----

def test_an_order_is_refused_before_the_network_unless_the_mode_is_live():
    wire = Wire()
    with pytest.raises(OrdersBlocked):
        place(client(wire, allowed=False))
    assert wire.sent == []


def test_the_mode_is_asked_again_for_every_order():
    wire, mode = Wire(), {"live": True}
    kite = KiteClient("key", "token", transport=wire, sleep=lambda s: None, may_send=lambda: mode["live"])
    place(kite)
    mode["live"] = False
    with pytest.raises(OrdersBlocked):
        place(kite)
    assert len(wire.sent) == 1


def test_a_live_order_is_a_plain_market_order_with_protection():
    wire = Wire()
    place(client(wire, True))
    method, path, form = wire.sent[0]
    assert (method, path) == ("POST", "/orders/regular")
    assert form == {"exchange": "NFO", "tradingsymbol": "NIFTY26DEC25000CE", "transaction_type": "BUY",
                    "order_type": "MARKET", "quantity": "65", "product": "NRML", "validity": "DAY",
                    "market_protection": "-1", "tag": "AT1a2b3c4d001"}      # no slicing: Zerodha refuses it for small orders


def test_slicing_is_only_sent_when_asked_for():
    wire = Wire()
    place(client(wire, True), autoslice=True)
    assert wire.sent[0][2]["autoslice"] == "true"


@pytest.mark.parametrize("changes", [
    {"transaction_type": "HOLD"}, {"exchange": "NSE"}, {"exchange": "MCX"}, {"quantity": 0},
    {"quantity": -5}, {"quantity": 1.5}, {"quantity": True}, {"product": "CNC"}, {"product": "MTF"},
    {"tag": "a b"}, {"tag": "x" * 21}, {"tag": ""}, {"tradingsymbol": "A&quantity=9"}])
def test_bad_order_values_never_reach_the_network(changes):
    wire = Wire()
    with pytest.raises(ValueError):
        place(client(wire, True), **changes)
    assert wire.sent == []


# ----- what Zerodha answers -----

def test_one_order_id():
    ids, errors = place(client(Wire(), True))
    assert (ids, errors) == (["151"], [])


def test_a_sliced_order_gives_every_slice_and_every_refusal():
    data = {"status": "success", "data": {"order_id": "9", "children": [
        {"order_id": "10"}, {"error": {"code": 400, "error_type": "MarginException",
                                       "message": "Insufficient funds", "data": None}}, {"order_id": "12"}]}}
    ids, errors = place(client(Wire(data=data), True))
    assert ids == ["10", "12"] and errors == ["Insufficient funds"]


def test_a_list_of_slices_is_also_understood():
    data = {"status": "success", "data": [{"order_id": "10"}, {"order_id": "11"}]}
    assert place(client(Wire(data=data), True)) == (["10", "11"], [])


def test_a_refusal_is_not_the_same_as_not_knowing():
    refused = Wire(400, {"status": "error", "message": "Insufficient funds", "error_type": "MarginException"})
    with pytest.raises(KiteRefused, match="Insufficient funds"):
        place(client(refused, True))
    down = Wire(502, {"status": "error", "message": "OMS down", "error_type": "NetworkException"})
    with pytest.raises(KiteError) as caught:
        place(client(down, True))
    assert not isinstance(caught.value, KiteRefused)         # it may or may not have been placed


def test_a_network_failure_is_not_a_refusal():
    def broken(method, url, headers, body):
        raise KiteError("Zerodha not reachable (TimeoutError)")
    with pytest.raises(KiteError) as caught:
        place(KiteClient("key", "token", transport=broken, sleep=lambda s: None, may_send=lambda: True))
    assert not isinstance(caught.value, KiteRefused)


# ----- cancelling -----

def test_cancel_an_order_and_a_gtt():
    wire = Wire(data={"status": "success", "data": {"order_id": "77"}})
    kite = client(wire, True)
    kite.cancel_order("regular", "77")
    kite.cancel_order("amo", "78")
    kite.delete_gtt(5)
    assert [(m, p) for m, p, _ in wire.sent] == [
        ("DELETE", "/orders/regular/77"), ("DELETE", "/orders/amo/78"), ("DELETE", "/gtt/triggers/5")]


def test_a_cancel_is_refused_when_not_live_unless_it_is_our_own_stopping():
    wire = Wire()
    with pytest.raises(OrdersBlocked):
        client(wire, False).cancel_order("regular", "77")
    assert wire.sent == []
    client(wire, False).cancel_order("regular", "77", stopping=True)      # our own waiting order
    assert wire.sent[0][:2] == ("DELETE", "/orders/regular/77")
    with pytest.raises(OrdersBlocked):                                    # but never a GTT
        client(wire, False).delete_gtt(5)


@pytest.mark.parametrize("variety,order_id", [("co", "77"), ("iceberg", "77"), ("regular", "7/../9"),
                                              ("regular", ""), ("regular", "7;8"), ("../gtt", "7")])
def test_only_plain_orders_can_be_cancelled(variety, order_id):
    wire = Wire()
    with pytest.raises((OrdersBlocked, ValueError)):
        client(wire, True).cancel_order(variety, order_id)
    assert wire.sent == []


# ----- reading, which is always allowed -----

def test_order_book_and_gtt_list_can_always_be_read():
    wire = Wire(data={"status": "success", "data": []})
    kite = client(wire, False)
    assert kite.get("/orders") == [] and kite.get("/gtt/triggers") == []


@pytest.mark.parametrize("method,path", [
    ("PUT", "/orders/regular/1"), ("POST", "/orders/amo"), ("POST", "/orders/co"), ("POST", "/orders/iceberg"),
    ("POST", "/gtt/triggers"), ("PUT", "/gtt/triggers/1"), ("POST", "/portfolio/positions"),
    ("PUT", "/portfolio/positions"), ("DELETE", "/orders/regular"), ("DELETE", "/orders"),
    ("GET", "/orders/regular"), ("POST", "/orders/regular/1")])
def test_everything_else_stays_impossible_even_when_live(method, path):
    wire = Wire()
    with pytest.raises(OrdersBlocked):
        client(wire, True).request(method, path)
    assert wire.sent == []


# ----- Zerodha is always called over IPv4, the address registered at Zerodha -----

def test_connections_to_zerodha_use_ipv4_only(monkeypatch):
    asked = []

    def look(host, port, family=0, type=0, *args):
        asked.append(family)
        raise socket.gaierror("stop here")

    monkeypatch.setattr(kite_client.socket, "getaddrinfo", look)
    with pytest.raises(OSError):
        kite_client.connect_ipv4(("api.kite.trade", 443), 5)
    assert asked == [socket.AF_INET]
