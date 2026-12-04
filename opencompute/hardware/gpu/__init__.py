"""GPU detection backends.

NVIDIA is implemented first. AMD and Intel backends can be added here later
without changing the detector or the models.
"""

from .nvidia import detect_nvidia_gpus

__all__ = ["detect_nvidia_gpus"]
