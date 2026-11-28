from enum import Enum


class StrictnessMode(str, Enum):
    STANDARD = "standard"
    LITE = "lite"


class JobStatus(str, Enum):
    QUEUED = "queued"
    COMPLETED = "completed"
