from enum import Enum


class StreamClass(str, Enum):
    """Five operational stream classes on the pick-and-sort conveyor."""
    OPERATIONAL = "operational"
    CONTAMINATED = "contaminated"
    REJECT = "reject"
    OVERFLOW = "overflow"
    UNKNOWN = "unknown"
