"""Small unit-conversion helpers for hardware values."""

BYTES_PER_MB = 1024 * 1024


def bytes_to_mb(value: int) -> int:
    """Convert bytes to whole MB, rounding down.

    NVIDIA and psutil report binary units (MiB) in practice; this project calls
    them MB consistently, as required by the hardware models.
    """
    return int(value) // BYTES_PER_MB
