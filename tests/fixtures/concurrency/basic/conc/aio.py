import asyncio


class Counter:
    """``worker`` awaits between its read and write of ``n``; ``other`` only calls a method."""

    def __init__(self):
        self.n = 0

    def start(self):
        asyncio.create_task(self.worker())
        asyncio.create_task(self.other())

    async def worker(self):
        v = self.n
        await asyncio.sleep(0)
        self.n = v + 1

    async def other(self):
        x = self.n
        self.note()
        self.n = x + 1

    def note(self):
        return None
