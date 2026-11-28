from dataclasses import dataclass, field
from datetime import datetime, timezone


@dataclass(slots=True)
class ProjectRecord:
    project_id: str
    name: str
    standard: str
    strictness_mode: str
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass(slots=True)
class ReportTemplateRecord:
    key: str
    version: str
    path: str
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
