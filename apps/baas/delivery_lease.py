"""A lost delivery claim belongs to the next worker, including during finalisation."""
from django.core.exceptions import ValidationError
from django.utils import timezone


class LeaseLost(ValidationError):
    """This worker can no longer record an outcome for the claimed job."""


def check_lease(job, fence):
    if (job.status != 'leased' or job.fence != fence
            or job.lease_until is None or job.lease_until <= timezone.now()):
        raise LeaseLost('Expired or superseded delivery worker fence')


def finish_if_current(job, fence, finish, *outcome):
    """Skip a known expiry and tolerate losing the lease while taking the final lock."""
    try:
        check_lease(job, fence)
        finish(job.pk, fence, *outcome)
    except LeaseLost:
        # A job was claimed. Continue the batch and leave recovery to the new owner.
        pass
    return True
