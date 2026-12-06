"""In-process pub/sub so both roles see request changes live (SSE)."""
from __future__ import annotations

import asyncio
import json
from typing import Any


class Hub:
    def __init__(self) -> None:
        self._subs: set[asyncio.Queue] = set()

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=100)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subs.discard(q)

    def publish(self, kind: str, payload: Any) -> None:
        msg = json.dumps({"kind": kind, "payload": payload}, ensure_ascii=False, default=str)
        for q in list(self._subs):
            try:
                q.put_nowait(msg)
            except asyncio.QueueFull:
                self._subs.discard(q)


hub = Hub()
