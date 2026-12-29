"""Correlate bot submissions across asyncio tasks and worker threads."""
import hashlib
import logging
import time
from contextlib import contextmanager
from contextvars import ContextVar

trace = ContextVar("review_trace", default="-")
log = logging.getLogger("review.trace")


def ref(value):
    return hashlib.sha256(str(value).encode()).hexdigest()[:16]


def event(stage, **fields):
    # Callers supply only controlled labels, numeric values or opaque references.
    log.info("trace=%s stage=%s %s", trace.get(), stage,
             " ".join(f"{k}={v}" for k, v in fields.items()))


@contextmanager
def step(stage, **fields):
    start = time.monotonic()
    event(stage, state="start", **fields)
    try:
        yield
    except Exception as exc:
        event(stage, state="failed", error=type(exc).__name__,
              ms=round((time.monotonic()-start)*1000), **fields)
        raise
    else:
        event(stage, state="ok", ms=round((time.monotonic()-start)*1000), **fields)


def configure():
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    log.propagate = False
