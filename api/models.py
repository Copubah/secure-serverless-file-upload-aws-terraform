"""
Pydantic models for request/response validation.
"""

from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field, field_validator
import re


ALLOWED_EXTENSIONS = {"pdf", "png", "jpg", "jpeg", "docx", "xlsx", "csv", "txt"}
MAX_FILENAME_LENGTH = 255


class UploadRequest(BaseModel):
    filename: str = Field(..., min_length=1, max_length=MAX_FILENAME_LENGTH)
    content_type: str = Field(default="application/octet-stream")
    file_size_bytes: int = Field(..., gt=0, le=10 * 1024 * 1024)  # max 10MB
    user_id: str = Field(default="anonymous", max_length=128)

    @field_validator("filename")
    @classmethod
    def validate_filename(cls, v: str) -> str:
        # Strip path traversal attempts
        v = v.replace("..", "").replace("/", "").replace("\\", "").strip()
        if not v:
            raise ValueError("Invalid filename")
        # Check extension
        ext = v.rsplit(".", 1)[-1].lower() if "." in v else ""
        if ext not in ALLOWED_EXTENSIONS:
            raise ValueError(f"File type '{ext}' not allowed. Allowed: {sorted(ALLOWED_EXTENSIONS)}")
        # Only allow safe characters
        if not re.match(r"^[\w\-. ]+$", v):
            raise ValueError("Filename contains invalid characters")
        return v

    @field_validator("user_id")
    @classmethod
    def validate_user_id(cls, v: str) -> str:
        if not re.match(r"^[\w\-@.]+$", v):
            raise ValueError("user_id contains invalid characters")
        return v


class UploadResponse(BaseModel):
    file_id: str
    upload_url: str
    s3_key: str
    expires_in_seconds: int


class FileMetadata(BaseModel):
    file_id: str
    user_id: str
    filename: str
    s3_key: str
    content_type: str
    file_size_bytes: int
    status: str
    uploaded_at: str
    download_url: Optional[str] = None
    processed_at: Optional[str] = None


class FileListResponse(BaseModel):
    files: list[FileMetadata]
    count: int


class ErrorResponse(BaseModel):
    error: str
    detail: Optional[str] = None
