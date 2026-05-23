"""
S3 service — handles presigned URL generation and DynamoDB metadata operations.
"""

import json
import logging
import os
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

logger = logging.getLogger(__name__)


class S3Service:
    def __init__(self):
        region = os.environ.get("AWS_REGION", "us-east-1")
        self.s3 = boto3.client("s3", region_name=region)
        self.dynamodb = boto3.resource("dynamodb", region_name=region)
        self.bucket = os.environ["S3_BUCKET_NAME"]
        self.table = self.dynamodb.Table(os.environ["DYNAMODB_TABLE_NAME"])
        self.presigned_url_expiry = int(os.environ.get("PRESIGNED_URL_EXPIRY_SECONDS", "600"))

    def generate_presigned_upload_url(
        self,
        filename: str,
        content_type: str,
        file_size_bytes: int,
        user_id: str,
    ) -> dict:
        file_id = str(uuid.uuid4())
        s3_key = f"uploads/{user_id}/{file_id}/{filename}"
        uploaded_at = datetime.now(timezone.utc).isoformat()

        try:
            presigned_url = self.s3.generate_presigned_url(
                "put_object",
                Params={
                    "Bucket": self.bucket,
                    "Key": s3_key,
                    "ContentType": content_type,
                },
                ExpiresIn=self.presigned_url_expiry,
            )
        except ClientError as exc:
            logger.error(f"Failed to generate presigned URL: {exc}")
            raise

        # Save pending metadata
        self.table.put_item(Item={
            "file_id": file_id,
            "uploaded_at": uploaded_at,
            "user_id": user_id,
            "filename": filename,
            "s3_key": s3_key,
            "content_type": content_type,
            "file_size_bytes": Decimal(str(file_size_bytes)),
            "status": "pending",
        })

        logger.info(json.dumps({
            "action": "presigned_url_generated",
            "file_id": file_id,
            "user_id": user_id,
        }))

        return {
            "file_id": file_id,
            "upload_url": presigned_url,
            "s3_key": s3_key,
            "expires_in_seconds": self.presigned_url_expiry,
        }

    def get_file_with_download_url(self, file_id: str, uploaded_at: str) -> Optional[dict]:
        response = self.table.get_item(
            Key={"file_id": file_id, "uploaded_at": uploaded_at},
            ConsistentRead=True,
        )
        item = response.get("Item")
        if not item:
            return None

        item = self._deserialize(item)

        try:
            download_url = self.s3.generate_presigned_url(
                "get_object",
                Params={"Bucket": self.bucket, "Key": item["s3_key"]},
                ExpiresIn=300,
            )
            item["download_url"] = download_url
        except ClientError as exc:
            logger.warning(f"Could not generate download URL for {file_id}: {exc}")

        return item

    def list_user_files(self, user_id: str, limit: int = 20) -> list[dict]:
        response = self.table.query(
            IndexName="UserIdIndex",
            KeyConditionExpression=Key("user_id").eq(user_id),
            ScanIndexForward=False,
            Limit=limit,
        )
        return [self._deserialize(item) for item in response.get("Items", [])]

    @staticmethod
    def _deserialize(obj):
        """Convert DynamoDB Decimal types to native Python types."""
        if isinstance(obj, dict):
            return {k: S3Service._deserialize(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [S3Service._deserialize(i) for i in obj]
        if isinstance(obj, Decimal):
            return int(obj) if obj % 1 == 0 else float(obj)
        return obj
