"""In-memory signals. Losing them is harmless: the database holds the truth."""
import asyncio
from collections import defaultdict
from uuid import UUID


class Hub:
    def __init__(self) -> None:
        self._pages: dict[UUID, set[asyncio.Event]] = defaultdict(set)
        self.timers = asyncio.Event()
        self._tasks: set[asyncio.Task] = set()

    def join(self, session_id: UUID) -> asyncio.Event:
        signal = asyncio.Event()
        self._pages[session_id].add(signal)
        return signal

    def leave(self, session_id: UUID, signal: asyncio.Event) -> None:
        self._pages[session_id].discard(signal)
        if not self._pages[session_id]:
            del self._pages[session_id]

    def changed(self, session_id: UUID) -> None:
        for signal in self._pages.get(session_id, ()):
            signal.set()

    def later(self, work) -> None:
        """Run a side effect, such as closing a room, without holding a transaction open."""
        task = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def wake_timers(self) -> None:
        self.timers.set()


hub = Hub()
