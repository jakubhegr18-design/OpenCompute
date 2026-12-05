"""OpenCompute Worker Agent.

The agent detects local hardware, registers with the Coordinator and keeps the
registration alive with heartbeats. It is separate from the Coordinator and
does not perform resource monitoring or inference yet.
"""

from .client import (
    CoordinatorClient,
    CoordinatorError,
    CoordinatorProtocolError,
    CoordinatorResponseError,
    CoordinatorUnavailableError,
)
from .config import AgentSettings
from .mapping import (
    HardwareRegistrationError,
    InvalidHardwareError,
    MissingHardwareError,
    build_registration,
)
from .monitoring import ResourceSampler
from .runner import WorkerAgent

__all__ = [
    "AgentSettings",
    "CoordinatorClient",
    "CoordinatorError",
    "CoordinatorProtocolError",
    "CoordinatorResponseError",
    "CoordinatorUnavailableError",
    "HardwareRegistrationError",
    "InvalidHardwareError",
    "MissingHardwareError",
    "ResourceSampler",
    "WorkerAgent",
    "build_registration",
]
