"""Shared serialization, validation, and type helpers for API schemas."""

import re
from datetime import datetime, timezone
from typing import Annotated

from fastapi import Path
from pydantic import BeforeValidator, PlainSerializer, StringConstraints

# name and the two labels are single path components concatenated into
# /sources/<label> and /destinations/<label>/<name>. The whitelist requires a
# leading word character (\w — unicode letters, digits, underscore) so '.',
# '..', and hidden '.name' directories are rejected, then allows word
# characters, spaces, inner dots, and hyphens. '/' is excluded entirely, so a
# value can never traverse outside the root it is joined to.
_PATH_COMPONENT_RE = re.compile(r"^[\w][\w .-]*$")


def _utc_iso(value: datetime | None) -> str | None:
    """Render a datetime as a UTC ISO 8601 string ending in ``Z``.

    The DB stores naive UTC values (see ``app.core.time.utcnow_naive``). If we
    serialize them without a tz designator, ``new Date(...)`` in the browser
    treats them as LOCAL time, which makes a PST user see UTC clock values
    rendered verbatim as PST. The trailing ``Z`` tells JS the instant is UTC
    so ``toLocaleString()`` can convert to the user's local zone.

    Naive values are assumed to be UTC. Tz-aware values are normalized to
    UTC first so a stray non-UTC datetime cannot leak the wrong offset.
    """
    if value is None:
        return None
    if value.tzinfo is None:
        return value.isoformat() + "Z"
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


UTCDateTime = Annotated[
    datetime,
    PlainSerializer(_utc_iso, return_type=str, when_used="json"),
]
"""Use in place of ``datetime`` on API response schemas so JSON output is
always a UTC ISO 8601 string with a ``Z`` suffix. Optional fields stay
``None``; in-process ``model_dump()`` (python mode) still returns the
original ``datetime`` object.
"""


def _strip_text(value: object) -> object:
    return value.strip() if isinstance(value, str) else value


StrippedLabel = Annotated[
    str, BeforeValidator(_strip_text), StringConstraints(min_length=1, max_length=64)
]
PositiveId = Annotated[int, Path(ge=1, le=1_000_000_000)]


def validate_label(value: str, field_name: str) -> str:
    """Validate a mount label or job name as one safe path component.

    Rejects the path-traversal vectors ('/', '.', '..') outright: a
    source_label of '..' would resolve /sources/.. to the container root and
    silently back up the filesystem, and a name of '..' would point the
    repository at /destinations. The remaining whitelist keeps any reasonable
    directory name working (unicode letters and digits included).
    """
    if not _PATH_COMPONENT_RE.fullmatch(value):
        raise ValueError(
            f"{field_name} must start with a letter, digit, or underscore and "
            f"may contain only letters, digits, underscores, spaces, dots, "
            f"and hyphens ('/', '.', and '..' are not allowed)"
        )
    return value
