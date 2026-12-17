"""The only doorway to a broker. A Zerodha version will implement the same methods."""
from typing import Protocol


class Broker(Protocol):
    def step(self) -> None: ...
    def health(self) -> tuple: ...                   # (ok, text)
    def prices_flowing(self) -> bool: ...            # the live feed is delivering
    def feed_alive(self) -> bool: ...                # the live feed at least answers
    def last_update(self): ...                       # time of last prices, or None
    def booked(self) -> list: ...                     # today's closed P&L, per line
    def positions(self) -> list: ...                 # list[Leg], open F&O positions
    def holdings(self) -> list: ...                  # list[Leg], view only
    def quotes(self) -> dict: ...                    # key -> Quote
    def indices(self) -> list: ...                   # list[dict]
    def fills_since(self, cursor: int) -> tuple: ... # (list[Fill], new cursor)
    def desk(self, mode: str): ...                   # reads and sends orders for an exit
    def snapshot(self) -> dict: ...
    def restore(self, data: dict) -> None: ...
