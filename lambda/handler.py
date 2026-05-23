"""
Lambda handler for secure file upload system.
Handles both:
  - API Gateway HTTP API events (direct upload / presigned URL generation)
  - S3 ObjectCreated events (post-upload metadata processing)
"""

import json
import logging
import os
import uuid
from datetime import datetime, timezone

import boto3
from aws_xray_sdk.core import patch_all, xray_recorder

from utils.dynamodb import save_file_metadata, get_file_metadata, list_user_files
from utils.secrets import get_secret
from utils.tracing import traced

# Patch all supported boto3 clients for X-Ray tracing
patch_all()

logger = logging.getLogger()
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

S3_BUCKET = os.environ["S3_BUCKET_NAME"]
DYNAMODB_TABLE = os.environ["DYNAMODB_TABLE_NAME"]
SECRET_ARN = os.environ["SECRET_ARN"]
ENVIRONMENT = os.environ.get("ENVIRONMENT", "prod")

s3_client = boto3.client("s3")


# ─────────────────────────────────────────────
# Main Handler
# ─────────────────────────────────────────────

def lambda_handler(event, context):
    """Route incoming events to the correct handler."""
    logger.info(json.dumps({
        "event_type": _detect_event_type(event),
        "request_id": context.aws_request_id,
        "function_name": context.function_name,
    }))

    try:
        # S3 event trigger
        if "Records" in event and event["Records"][0].get("eventSource") == "aws:s3":
            return handle_s3_event(event, context)

        # API Gateway HTTP API event
        if "requestContext" in event and "http" in event.get("requestContext", {}):
            return handle_api_event(event, context)

        logger.warning("Unrecognised event structure", extra={"event_keys": list(event.keys())})
        return _response(400, {"error": "Unrecognised event type"})

    except Exception as exc:
        logger.exception("Unhandled exception in lambda_handler")
        return _response(500, {"error": "Internal server error", "request_id": context.aws_request_id})


# ─────────────────────────────────────────────
# API Gateway Handler
# ─────────────────────────────────────────────

@traced("handle_api_event")
def handle_api_event(event: dict, context) -> dict:
    method = event["requestContext"]["http"]["method"]
    path = event["requestContext"]["http"]["path"]

    if method == "POST" and path == "/upload":
        return handle_upload_request(event, context)

    if method == "GET" and path.startswith("/files/"):
        file_id = event.get("pathParameters", {}).get("file_id")
        return handle_get_file(file_id, event, context)

    if method == "GET" and path == "/files":
        return handle_list_files(event, context)

    return _response(404, {"error": "Route not found"})


@traced("handle_upload_request")
def handle_upload_request(event: dict, context) -> dict:
    """
    Generate a presigned S3 PUT URL for direct client upload.
    The client uploads directly to S3; Lambda is not in the data path.
    """
    secrets = get_secret(SECRET_ARN)
    allowed_types = secrets.get("allowed_file_types", "pdf,png,jpg,jpeg").split(",")
    max_size_mb = int(secrets.get("max_file_size_mb", "10"))

    body = _parse_body(event)
    if not body:
        return _response(400, {"error": "Request body is required"})

    filename = body.get("filename", "").strip()
    content_type = body.get("content_type", "application/octet-stream")
    user_id = body.get("user_id", "anonymous")
    file_size = body.get("file_size_bytes", 0)

    # Validate filename
    if not filename:
        return _response(400, {"error": "filename is required"})

    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if extension not in allowed_types:
        return _response(400, {
            "error": f"File type '{extension}' not allowed",
            "allowed_types": allowed_types
        })

    # Validate file size
    if file_size > max_size_mb * 1024 * 1024:
        return _response(400, {"error": f"File exceeds maximum size of {max_size_mb}MB"})

    file_id = str(uuid.uuid4())
    s3_key = f"uploads/{user_id}/{file_id}/{filename}"

    # Generate presigned PUT URL (client uploads directly to S3)
    presigned_url = s3_client.generate_presigned_url(
        "put_object",
        Params={
            "Bucket": S3_BUCKET,
            "Key": s3_key,
            "ContentType": content_type,
        },
        ExpiresIn=600,  # 10 minutes
    )

    # Save pending metadata to DynamoDB
    save_file_metadata({
        "file_id": file_id,
        "user_id": user_id,
        "filename": filename,
        "s3_key": s3_key,
        "content_type": content_type,
        "file_size_bytes": file_size,
        "status": "pending",
        "uploaded_at": datetime.now(timezone.utc).isoformat(),
        "environment": ENVIRONMENT,
    })

    logger.info(json.dumps({
        "action": "presigned_url_generated",
        "file_id": file_id,
        "user_id": user_id,
        "s3_key": s3_key,
    }))

    return _response(200, {
        "file_id": file_id,
        "upload_url": presigned_url,
        "s3_key": s3_key,
        "expires_in_seconds": 600,
    })


@traced("handle_get_file")
def handle_get_file(file_id: str, event: dict, context) -> dict:
    if not file_id:
        return _response(400, {"error": "file_id is required"})

    # Extract uploaded_at from query params (required for DynamoDB range key lookup)
    query_params = event.get("queryStringParameters") or {}
    uploaded_at = query_params.get("uploaded_at")
    if not uploaded_at:
        return _response(400, {"error": "uploaded_at query parameter is required"})

    metadata = get_file_metadata(file_id, uploaded_at)
    if not metadata:
        return _response(404, {"error": "File not found"})

    # Generate presigned GET URL
    presigned_url = s3_client.generate_presigned_url(
        "get_object",
        Params={"Bucket": S3_BUCKET, "Key": metadata["s3_key"]},
        ExpiresIn=300,
    )

    return _response(200, {**metadata, "download_url": presigned_url})


@traced("handle_list_files")
def handle_list_files(event: dict, context) -> dict:
    query_params = event.get("queryStringParameters") or {}
    user_id = query_params.get("user_id", "anonymous")
    limit = min(int(query_params.get("limit", "20")), 100)

    files = list_user_files(user_id, limit)
    return _response(200, {"files": files, "count": len(files)})


# ─────────────────────────────────────────────
# S3 Event Handler
# ─────────────────────────────────────────────

@traced("handle_s3_event")
def handle_s3_event(event: dict, context) -> dict:
    """Process S3 ObjectCreated events — update metadata status to 'uploaded'."""
    for record in event["Records"]:
        bucket = record["s3"]["bucket"]["name"]
        key = record["s3"]["object"]["key"]
        size = record["s3"]["object"].get("size", 0)
        etag = record["s3"]["object"].get("eTag", "")

        logger.info(json.dumps({
            "action": "s3_object_created",
            "bucket": bucket,
            "key": key,
            "size": size,
        }))

        # Extract file_id from key pattern: uploads/{user_id}/{file_id}/{filename}
        parts = key.split("/")
        if len(parts) >= 3:
            file_id = parts[2]
            _update_file_status(file_id, key, size, etag)

    return {"statusCode": 200, "body": "S3 event processed"}


def _update_file_status(file_id: str, s3_key: str, size: int, etag: str):
    """Update DynamoDB record status from 'pending' to 'uploaded'."""
    import boto3
    dynamodb = boto3.resource("dynamodb")
    table = dynamodb.Table(DYNAMODB_TABLE)

    # Query by file_id to get the sort key
    response = table.query(
        KeyConditionExpression=boto3.dynamodb.conditions.Key("file_id").eq(file_id),
        Limit=1,
    )

    if not response.get("Items"):
        logger.warning(f"No DynamoDB record found for file_id={file_id}")
        return

    item = response["Items"][0]
    table.update_item(
        Key={"file_id": file_id, "uploaded_at": item["uploaded_at"]},
        UpdateExpression="SET #status = :status, file_size_bytes = :size, etag = :etag, processed_at = :ts",
        ExpressionAttributeNames={"#status": "status"},
        ExpressionAttributeValues={
            ":status": "uploaded",
            ":size": size,
            ":etag": etag,
            ":ts": datetime.now(timezone.utc).isoformat(),
        },
    )
    logger.info(json.dumps({"action": "metadata_updated", "file_id": file_id, "status": "uploaded"}))


# ─────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────

def _parse_body(event: dict) -> dict | None:
    body = event.get("body")
    if not body:
        return None
    if event.get("isBase64Encoded"):
        import base64
        body = base64.b64decode(body).decode("utf-8")
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        return None


def _response(status_code: int, body: dict) -> dict:
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
        },
        "body": json.dumps(body),
    }


def _detect_event_type(event: dict) -> str:
    if "Records" in event:
        return event["Records"][0].get("eventSource", "unknown")
    if "requestContext" in event:
        return "apigateway"
    return "unknown"
