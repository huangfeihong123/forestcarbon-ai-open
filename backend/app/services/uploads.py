from __future__ import annotations

from pathlib import Path
from uuid import uuid4

from fastapi import UploadFile

from app.core.config import settings


def save_uploaded_file(project_name: str, category: str, upload: UploadFile) -> str:
    uploads_dir = Path(settings.repository_root) / "artifacts" / "uploads" / project_name / category
    uploads_dir.mkdir(parents=True, exist_ok=True)
    suffix = Path(upload.filename or "upload.bin").suffix
    destination = uploads_dir / f"{uuid4().hex}{suffix}"
    destination.write_bytes(upload.file.read())
    return str(destination)