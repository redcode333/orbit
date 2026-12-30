"""Follow the event log from any point, then keep up with new events."""

import asyncio
from collections.abc import AsyncIterator

from orbit.models import Event
from orbit.store import Store

BATCH = 500


async def follow(store: Store, after: int, keepalive: float) -> AsyncIterator[Event | None]:
    """Yield every event with an id above `after`, once each. None means nothing new for a while."""
    db = store.db
    while not db.closing:
        # Taken before reading, so a write that lands after the read still wakes us.
        changed = db.changed
        if events := store.events(after, BATCH):
            for event in events:
                yield event
                after = event.id
                if db.closing:
                    return
            continue
        try:
            async with asyncio.timeout(keepalive):
                await changed.wait()
        except TimeoutError:
            yield None
