"""Small async interval loop helper with cancellation and per-instance binding."""
from __future__ import annotations

import asyncio
import inspect


class Loop:
    def __init__(self, coro, *, seconds: float, count: int | None):
        if not inspect.iscoroutinefunction(coro):
            raise TypeError("A task loop must be async")
        if seconds <= 0 or count is not None and (type(count) is not int or count < 1):
            raise ValueError("Expected a positive interval and count")
        self.coro, self.seconds, self.count = coro, seconds, count
        self._task = None
        self._before = None
        self._binding_key = f"__matador_task_{id(self)}"
        self._stop = False
        self.current_loop = 0

    def __get__(self, instance, owner):
        if instance is None:
            return self
        if self._binding_key not in instance.__dict__:
            bound = Loop(self.coro.__get__(instance, owner), seconds=self.seconds, count=self.count)
            if self._before:
                bound._before = self._before.__get__(instance, owner)
            instance.__dict__[self._binding_key] = bound
        return instance.__dict__[self._binding_key]

    def before_loop(self, coro):
        if not inspect.iscoroutinefunction(coro):
            raise TypeError("before_loop must be async")
        self._before = coro
        return coro

    async def __call__(self, *args, **kwargs):
        return await self.coro(*args, **kwargs)

    async def _run(self, args, kwargs):
        self.current_loop = 0
        if self._before:
            await self._before()
        while not self._stop:
            await self.coro(*args, **kwargs)
            self.current_loop += 1
            if self._stop or self.count is not None and self.current_loop >= self.count:
                break
            await asyncio.sleep(self.seconds)

    def start(self, *args, **kwargs):
        if self.is_running():
            raise RuntimeError("Loop already running")
        self._stop = False
        self._task = asyncio.create_task(self._run(args, kwargs))
        return self._task

    def is_running(self):
        return self._task is not None and not self._task.done()

    def get_task(self):
        return self._task

    def cancel(self):
        if self.is_running():
            self._task.cancel()

    def stop(self):
        self._stop = True


def loop(*, seconds: float = 0, minutes: float = 0, hours: float = 0, count: int | None = None):
    def decorate(coro):
        return Loop(coro, seconds=seconds + minutes * 60 + hours * 3600, count=count)
    return decorate
