"""In-node progress reporting for long-running agent steps.

LangGraph only yields state after a node finishes, and the Researcher node
(search, page fetches, embedding every chunk) can run for minutes on a local
embedding model. Code inside a node calls ``report()``; the streaming route
installs a reporter that forwards the update as an SSE event and checks for a
user cancel. Without an installed reporter, ``report()`` is a no-op.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar

Reporter = Callable[[str, dict], None]

_reporter: ContextVar[Reporter | None] = ContextVar("arbor_progress", default=None)
_cancel_check: ContextVar[Callable[[], None] | None] = ContextVar(
    "arbor_cancel_check", default=None
)


class RunCancelled(BaseException):
    """Raised from ``report()`` to abort a run the user stopped.

    Derives from BaseException so the broad ``except Exception`` handlers in
    retrieval and indexing cannot swallow it.
    """


def report(stage: str, **data: object) -> None:
    reporter = _reporter.get()
    if reporter is not None:
        reporter(stage, data)


def sleep(seconds: float) -> None:
    """Sleep, but abort promptly (RunCancelled) if the user stops the run.

    Used for provider back-off so a Stop does not wait for the full delay.
    """
    check = _cancel_check.get()
    if check is None:
        time.sleep(seconds)
        return
    deadline = time.monotonic() + seconds
    while True:
        check()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        time.sleep(min(0.5, remaining))


@contextmanager
def reporting(
    reporter: Reporter, cancel_check: Callable[[], None] | None = None
) -> Iterator[None]:
    token = _reporter.set(reporter)
    cancel_token = _cancel_check.set(cancel_check)
    try:
        yield
    finally:
        _cancel_check.reset(cancel_token)
        _reporter.reset(token)
