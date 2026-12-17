"""The live feed against a pretend WebSocket server on this PC."""
import json
import queue
import threading

from websockets.sync.server import serve

from algotrade.broker.kite_feed import KiteFeed
from fake_kite import frame, full_packet


def test_feed_subscribes_in_full_mode_and_delivers_prices():
    received, binary, text = queue.Queue(), queue.Queue(), queue.Queue()

    def handler(socket):
        for _ in range(2):
            received.put(json.loads(socket.recv()))
        socket.send(frame(full_packet(111, 190.5, 190.4, 190.6, 55)))
        socket.send('{"type": "order", "data": {}}')
        try:
            socket.recv()
        except Exception:
            pass

    with serve(handler, "127.0.0.1", 0) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        feed = KiteFeed("key", "token", binary.put, text.put)
        feed._url = f"ws://127.0.0.1:{server.socket.getsockname()[1]}"
        feed.subscribe([111])
        feed.start()
        assert received.get(timeout=5) == {"a": "subscribe", "v": [111]}
        assert received.get(timeout=5) == {"a": "mode", "v": ["full", [111]]}
        assert len(binary.get(timeout=5)) > 100
        assert "order" in text.get(timeout=5)
        feed.stop()
        server.shutdown()


def test_real_feed_reports_connection_ping_and_messages():
    from algotrade.broker.telemetry import Telemetry
    import time

    def handler(socket):
        socket.recv()
        socket.send(frame(full_packet(111, 190.5, 190.4, 190.6, 55)))
        try:
            socket.recv()
            socket.recv()
        except Exception:
            pass

    stats = Telemetry()
    with serve(handler, "127.0.0.1", 0) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        feed = KiteFeed("key", "token", lambda data: None, lambda text: None, telemetry=stats)
        feed._url = f"ws://127.0.0.1:{server.socket.getsockname()[1]}"
        feed.subscribe([111])
        feed.start()
        deadline = time.time() + 5
        while time.time() < deadline:
            live = stats.snapshot()["feed"]
            if live["ping_ms"] is not None and live["messages_last_minute"]:
                break
            time.sleep(0.05)
        feed.stop()
        server.shutdown()
    assert live["connected"] and live["messages_last_minute"] == 1 and live["ping_ms"] >= 0


def test_the_wait_between_reconnects_is_never_longer_than_five_seconds():
    from algotrade.broker.kite_feed import BACKOFF
    assert BACKOFF[0] == 1 and max(BACKOFF) == 5


def test_a_forced_reconnect_connects_again_and_says_why():
    import time
    from algotrade.broker.telemetry import Telemetry
    connections = queue.Queue()

    def handler(socket):
        connections.put(1)
        socket.recv()
        try:
            while True:
                socket.recv()
        except Exception:
            pass

    stats = Telemetry()
    with serve(handler, "127.0.0.1", 0) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        feed = KiteFeed("key", "token", lambda data: None, lambda text: None, telemetry=stats)
        feed._url = f"ws://127.0.0.1:{server.socket.getsockname()[1]}"
        feed.subscribe([111])
        feed.start()
        connections.get(timeout=5)
        time.sleep(0.3)
        feed.reconnect("heartbeats but no prices")
        connections.get(timeout=8)                        # it connected a second time
        assert stats.snapshot()["feed"]["last_problem"] == "heartbeats but no prices"
        feed.stop()
        server.shutdown()
