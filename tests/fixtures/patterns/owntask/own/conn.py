"""discarded-task where the project defines its own create_task (a connection that keeps its tasks)."""
import asyncio


async def work():
    return None


class Connection:
    def __init__(self):
        self._tasks = set()

    def create_task(self, coro):
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        return task


class Reader:
    def __init__(self, conn, loop):
        self._conn = conn                     # untyped: may be a Connection
        self._own = Connection()              # typed: project code
        self._loop = loop

    def good_untyped_receiver(self):
        self._conn.create_task(work())

    def good_typed_project_receiver(self):
        self._own.create_task(work())

    def bad_module_call(self):
        asyncio.create_task(work())
