"""
Upload router — delegates to S3Service for presigned URL generation.
"""

import logging
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import JSONResponse

from models import UploadRequest, UploadResponse, FileMetadata, FileListResponse, ErrorResponse
from services.s3_service import S3Service

logger = logging.getLogger(__name__)
router = APIRouter(tags=["uploads"])
s3_service = S3Service()


@router.post(
    "/upload",
    response_model=UploadResponse,
    status_code=status.HTTP_200_OK,
    responses={400: {"model": ErrorResponse}, 500: {"model": ErrorResponse}},
)
async def request_upload(payload: UploadRequest):
    """
    Request a presigned S3 URL for direct file upload.
    The client uses the returned URL to PUT the file directly to S3.
    """
    try:
        result = s3_service.generate_presigned_upload_url(
            filename=payload.filename,
            content_type=payload.content_type,
            file_size_bytes=payload.file_size_bytes,
            user_id=payload.user_id,
        )
        return result
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception:
        logger.exception("Failed to generate presigned URL")
        raise HTTPException(status_code=500, detail="Failed to initiate upload")


@router.get(
    "/files/{file_id}",
    response_model=FileMetadata,
    responses={404: {"model": ErrorResponse}},
)
async def get_file(
    file_id: str,
    uploaded_at: str = Query(..., description="ISO timestamp (sort key)"),
):
    """Retrieve file metadata and a presigned download URL."""
    try:
        result = s3_service.get_file_with_download_url(file_id, uploaded_at)
        if not result:
            raise HTTPException(status_code=404, detail="File not found")
        return result
    except HTTPException:
        raise
    except Exception:
        logger.exception(f"Failed to get file {file_id}")
        raise HTTPException(status_code=500, detail="Failed to retrieve file")


@router.get(
    "/files",
    response_model=FileListResponse,
    responses={400: {"model": ErrorResponse}},
)
async def list_files(
    user_id: str = Query(default="anonymous"),
    limit: int = Query(default=20, ge=1, le=100),
):
    """List files uploaded by a user."""
    try:
        files = s3_service.list_user_files(user_id, limit)
        return FileListResponse(files=files, count=len(files))
    except Exception:
        logger.exception(f"Failed to list files for user {user_id}")
        raise HTTPException(status_code=500, detail="Failed to list files")
