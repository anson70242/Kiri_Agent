"""What becomes of a group-file job after a failed attempt (a download or an upload), the way
the pipeline treats its drive jobs (backend.downloader.auto, `_finish_drive`):

- A failure is one error of the job. Its quick tries are the automatic download's
  (`download.auto.retry_minutes` apart, `max_errors` of them: no settings of its own). When
  they have all failed it gets SLOW_RETRIES more, each SLOW_RETRY_INTERVAL after the one
  before, and is given up on when the last of those fails: the way from the server to the
  drive's storage can be too slow for an upload for hours (seen 2026-12-09: 24% of packets
  lost in the evening, a 4 MB part not through in the drive CLI's 60 seconds). It is given
  up on at once when trying again cannot help (an address that is not QQ's).
- A lapsed authorization of the drive is neither an attempt nor an error: the job is tried
  again at the same interval and given up on DRIVE_LAPSE_GIVE_UP (72 hours) after the first
  lapsed try of the lapse. Any try that is not lapsed ends the lapse.

`Failure` says which of these happened, so the report can tell the first error, the give-up
and the first lapsed try, and keep quiet about the rest.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from enum import StrEnum

from backend.downloader.auto import DRIVE_LAPSE_GIVE_UP

from .jobs import GroupFileJob

# The slow tries after a job's quick ones have all failed (the owner's numbers, 2026-12-09).
SLOW_RETRIES = 3
SLOW_RETRY_INTERVAL = 3 * 3600.0


class Failure(StrEnum):
    FIRST_ERROR = "first_error"  # the job's first error: kept, tried again
    LATER_ERROR = "later_error"  # another error: kept, tried again
    GIVEN_UP = "given_up"  # too many errors, or the authorization stayed lapsed too long: dropped
    FIRST_LAPSE = "first_lapse"  # the first lapsed try of a lapse: kept, tried again
    LATER_LAPSE = "later_lapse"  # still lapsed: kept, tried again


@dataclass(frozen=True)
class AfterFailure:
    job: GroupFileJob  # the job as changed (errors, last error, next try, lapse); saved when kept
    failure: Failure
    reason: str  # what to tell: the attempt's reason, or why the lapse was given up on

    @property
    def kept(self) -> bool:
        return self.failure is not Failure.GIVEN_UP


def after_failure(job: GroupFileJob, reason: str, lapsed: bool, now: float, *,
                  retry_interval: float, max_errors: int, slow_retries: int = SLOW_RETRIES,
                  slow_retry_interval: float = SLOW_RETRY_INTERVAL, final: bool = False) -> AfterFailure:
    """The job after an attempt that failed with `reason`; `lapsed`: the drive's
    authorization had lapsed; `final`: trying again cannot help. `max_errors` quick tries
    `retry_interval` apart, then `slow_retries` more `slow_retry_interval` apart. The
    attempt is over: its upload is no longer running."""
    job = dataclasses.replace(job, uploading=False, last_error=reason, next_try=now + retry_interval)
    if lapsed:
        first = job.lapsed_since is None
        if job.lapsed_since is None:
            job.lapsed_since = now
        if now - job.lapsed_since >= DRIVE_LAPSE_GIVE_UP:
            reason = f"网盘授权失效后等了 {DRIVE_LAPSE_GIVE_UP / 3600:g} 小时仍没有重新授权"
            job.last_error = reason
            return AfterFailure(job, Failure.GIVEN_UP, reason)
        return AfterFailure(job, Failure.FIRST_LAPSE if first else Failure.LATER_LAPSE, reason)
    job.lapsed_since = None  # a try that is not lapsed ends the lapse
    job.errors += 1
    if final or job.errors >= max_errors + slow_retries:
        return AfterFailure(job, Failure.GIVEN_UP, reason)
    if job.errors >= max_errors:  # the quick tries are over
        job.next_try = now + slow_retry_interval
    return AfterFailure(job, Failure.FIRST_ERROR if job.errors == 1 else Failure.LATER_ERROR, reason)
