"""Asyncio tasks and loop callbacks: one-loop detection shapes."""

import asyncio


class Fetcher:
    def __init__(self):
        self.cache = {}
        self.n = 0

    async def fetch(self, key):
        await asyncio.sleep(0)
        self.cache[key] = self.n
        self.n += 1
        return self.cache[key]

    async def main(self):
        t1 = asyncio.create_task(self.fetch("a"))
        t2 = asyncio.create_task(self.fetch("b"))
        return await asyncio.gather(t1, t2)


def run():
    return asyncio.run(Fetcher().main())
