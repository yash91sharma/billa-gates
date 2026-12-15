"""Where the container's mounts live — the one definition of each root.

Sources are mounted read-only at ``/sources/<label>``; destinations, one mount
point per drive, at ``/destinations/<label>``. Modules read these through
``paths.X`` at call time, so a test patches ``app.core.paths`` once.
"""

SOURCES_ROOT: str = "/sources"
DESTINATIONS_ROOT: str = "/destinations"
