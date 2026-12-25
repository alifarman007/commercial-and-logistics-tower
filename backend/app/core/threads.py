"""Run blocking work beside the event loop."""

import asyncio
from collections.abc import Callable


async def run_to_end[T](function: Callable[..., T], *args: object) -> T:
    """Like asyncio.to_thread, but the function has always ended when this returns, even when cancelled.

    A pipe must not be closed while a thread uses it, a clean-up must not stop halfway, and data that a
    thread is changing must not be read.
    """
    work = asyncio.get_running_loop().run_in_executor(None, function, *args)
    cancelled = None
    while not work.done():
        try:
            await asyncio.wait([work])
        except asyncio.CancelledError as error:
            cancelled = error
    if cancelled:
        work.exception()  # marks it as seen
        raise cancelled
    return work.result()
