"""Cancellation belongs to evaluation, independent of HTTP adapters."""
from .selfplay import JobInterrupted


class JobCancelled(JobInterrupted):
    pass
