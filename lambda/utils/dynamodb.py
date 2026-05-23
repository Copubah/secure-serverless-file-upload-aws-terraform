"""
DynamoDB helper functions for file metadata operations.
"""

import json
import logging
import os
from decimal import Decimal
from typing import Optional

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

logger = logging.getLogger(__name__)

_dynamodb = boto3.resource("dynamodb")
_table = _dynamodb.Table(os.environ["DYNAMODB_TABLE_NAME"])


def save_file_metadata(metadata: dict) -> bool:
    """Write a new file metadata record to DynamoDB."""
    try:
        # Convert float values to Decimal for DynamoDB compatibility
        item = _sanitize_for_dynamodb(metadata)
        _table.put_item(
            Item=item,
            ConditionExpression="attribute_not_exists(file_id)",  # prevent overwrites
        )
        logger.info(json.dumps({
            "action": "metadata_saved",
            "file_id": metadata.get("file_id"),
        }))
        return True
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            logger.warning(f"Duplicate file_id detected: {metadata.get('file_id')}")
            return False
        logger.exception("Failed to save file metadata")
        raise


def get_file_metadata(file_id: str, uploaded_at: str) -> Optional[dict]:
    """Retrieve a single file metadata record by primary key."""
    try:
        response = _table.get_item(
            Key={"file_id": file_id, "uploaded_at": uploaded_at},
            ConsistentRead=True,
        )
        item = response.get("Item")
        return _sanitize_from_dynamodb(item) if item else None
    except ClientError:
        logger.exception(f"Failed to get file metadata for file_id={file_id}")
        raise


def list_user_files(user_id: str, limit: int = 20) -> list[dict]:
    """List files for a user via the UserIdIndex GSI."""
    try:
        response = _table.query(
            IndexName="UserIdIndex",
            KeyConditionExpression=Key("user_id").eq(user_id),
            ScanIndexForward=False,  # newest first
            Limit=limit,
        )
        return [_sanitize_from_dynamodb(item) for item in response.get("Items", [])]
    except ClientError:
        logger.exception(f"Failed to list files for user_id={user_id}")
        raise


def update_file_status(file_id: str, uploaded_at: str, status: str, extra: dict = None):
    """Update the status field of a file metadata record."""
    update_expr = "SET #status = :status"
    expr_names = {"#status": "status"}
    expr_values = {":status": status}

    if extra:
        for k, v in extra.items():
            update_expr += f", {k} = :{k}"
            expr_values[f":{k}"] = v

    try:
        _table.update_item(
            Key={"file_id": file_id, "uploaded_at": uploaded_at},
            UpdateExpression=update_expr,
            ExpressionAttributeNames=expr_names,
            ExpressionAttributeValues=expr_values,
        )
    except ClientError:
        logger.exception(f"Failed to update status for file_id={file_id}")
        raise


# ─────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────

def _sanitize_for_dynamodb(obj):
    """Recursively convert floats to Decimal for DynamoDB."""
    if isinstance(obj, dict):
        return {k: _sanitize_for_dynamodb(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize_for_dynamodb(i) for i in obj]
    if isinstance(obj, float):
        return Decimal(str(obj))
    return obj


def _sanitize_from_dynamodb(obj):
    """Recursively convert Decimal back to int/float for JSON serialisation."""
    if isinstance(obj, dict):
        return {k: _sanitize_from_dynamodb(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize_from_dynamodb(i) for i in obj]
    if isinstance(obj, Decimal):
        return int(obj) if obj % 1 == 0 else float(obj)
    return obj
