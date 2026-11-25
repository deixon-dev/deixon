"""discarded-task: a task started and dropped where it is created."""
import asyncio
from asyncio import create_task


async def work():
    return None


def on_done(task):
    return None


class Conn:
    def __init__(self, loop):
        self._loop = loop
        self._task = None
        self._tasks = set()

    async def _send(self):
        return None

    def bad_loop_method(self):
        self._loop.create_task(self._send())

    def bad_nested_cancel(self):
        async def cancel():
            return None
        self._loop.create_task(cancel())

    def bad_module(self):
        asyncio.create_task(work())

    def bad_imported_name(self):
        create_task(work())

    def bad_ensure(self):
        asyncio.ensure_future(work())

    def good_kept(self):
        self._task = self._loop.create_task(self._send())

    def good_stored(self):
        self._tasks.add(asyncio.create_task(work()))

    def good_chained(self):
        asyncio.ensure_future(work()).add_done_callback(on_done)

    def good_returned(self):
        return asyncio.create_task(work())

    async def good_awaited(self):
        await asyncio.create_task(work())

    def good_existing_future(self, fut):
        asyncio.ensure_future(fut)

    async def good_task_group(self):
        async with asyncio.TaskGroup() as tg:
            tg.create_task(work())

    def good_gather(self):
        asyncio.gather(work(), work())
