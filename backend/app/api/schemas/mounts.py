"""Pydantic schemas for mount-related endpoints."""

from pydantic import BaseModel, field_validator, model_validator

from app.api.schemas.base import UTCDateTime, validate_label


class RenameDestinationRequest(BaseModel):
    """Payload for POST /api/mounts/destinations/rename."""

    old_label: str
    new_label: str

    @field_validator("new_label")
    @classmethod
    def validate_new_label(cls, v: str) -> str:
        # new_label becomes destination_label on every affected job, which is
        # concatenated into the repo path — same traversal rules as job labels.
        return validate_label(v, "new_label")

    @model_validator(mode="after")
    def labels_must_differ(self) -> "RenameDestinationRequest":
        if self.old_label == self.new_label:
            raise ValueError("old_label and new_label must be different")
        return self


class AffectedJob(BaseModel):
    """Job updated by a destination rename."""

    id: str
    name: str


class RenameDestinationResult(BaseModel):
    """Response returned after a successful destination rename."""

    affected_jobs: list[AffectedJob]


class DestinationUsage(BaseModel):
    """Capacity of one destination, as measured by services/destination_usage.

    The byte fields are reported exactly as the kernel gave them, so
    `used_bytes + free_bytes` does **not** equal `total_bytes`: the difference is
    `reserved_bytes` (root-reserved blocks). `free_bytes` is what a backup may
    actually write and is never derived as total - used, and `percent_used`
    divides by `total_bytes` so it agrees with the numbers beside it — see the
    module docstring of app/services/destination_usage.py for why both matter.

    Every figure is Optional because a detached, unreadable or hung destination
    yields a row with `available=false` and a reason instead of invented zeros.
    """

    label: str
    path: str
    available: bool
    unavailable_reason: str | None = None
    total_bytes: int | None = None
    used_bytes: int | None = None
    free_bytes: int | None = None
    reserved_bytes: int | None = None
    percent_used: float | None = None
    # Opaque device identity, exposed only so the UI can spot two labels that
    # are folders on one drive and refuse to add their capacities together.
    filesystem_id: str | None = None
    is_separate_mount: bool | None = None
    shares_filesystem_with: list[str] = []
    sentinel_present: bool | None = None
    job_count: int = 0
    job_names: list[str] = []
    measured_at: UTCDateTime


class DestinationUsageResponse(BaseModel):
    """Response for GET /api/mounts/destinations/usage.

    `measured_at` is the **oldest** row's timestamp: it drives the page's
    "as of …" line, which must never claim to be fresher than the stalest figure
    on screen. It falls back to now when there are no destinations at all.
    """

    measured_at: UTCDateTime
    destinations: list[DestinationUsage]
