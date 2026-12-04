"""Print a JSON hardware snapshot.

Usage:
    python -m opencompute.hardware
"""

from __future__ import annotations

import json
import logging

from .detector import detect_hardware


def main() -> None:
    logging.basicConfig(level=logging.WARNING)
    hardware = detect_hardware()
    print(json.dumps(hardware.model_dump(mode="json"), indent=2))


if __name__ == "__main__":
    main()
