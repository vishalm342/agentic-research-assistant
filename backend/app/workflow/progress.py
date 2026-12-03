"""In-node progress reporting for long-running agent steps.

LangGraph only yields state after a node finishes, and the Researcher node
(search, page fetches, embedding every chunk) can run for minutes on a local
embedding model. Code inside a node calls ``report()``; the streaming route
installs a reporter that forwards the update as an SSE event and checks for a
user cancel. Without an installed reporter, ``report()`` is a no-op.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar

Reporter = Callable[[str, dict], None]

_reporter: ContextVar[Reporter | None] = ContextVar("arbor_progress", default=None)


class RunCancelled(BaseException):
    """Raised from ``report()`` to abort a run the user stopped.

    Derives from BaseException so the broad ``except Exception`` handlers in
    retrieval and indexing cannot swallow it.
    """


def report(stage: str, **data: object) -> None:
    reporter = _reporter.get()
    if reporter is not None:
        reporter(stage, data)


@contextmanager
def reporting(reporter: Reporter) -> Iterator[None]:
    token = _reporter.set(reporter)
    try:
        yield
    finally:
        _reporter.reset(token)
