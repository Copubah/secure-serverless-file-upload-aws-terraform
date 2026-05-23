"""
Secrets Manager helper with in-memory caching.
Avoids a Secrets Manager API call on every Lambda invocation.
"""

import json
import logging
import os
from functools import lru_cache

import boto3
from botocore.exceptions import ClientError

logger = logging.getLogger(__name__)

_secrets_client = boto3.client("secretsmanager", region_name=os.environ.get("AWS_REGION", "us-east-1"))


@lru_cache(maxsize=10)
def get_secret(secret_arn: str) -> dict:
    """
    Retrieve and cache a secret from Secrets Manager.
    Cache is per Lambda execution environment (warm invocations reuse it).
    """
    try:
        response = _secrets_client.get_secret_value(SecretId=secret_arn)
        secret_string = response.get("SecretString")
        if secret_string:
            return json.loads(secret_string)
        # Binary secret
        import base64
        return {"raw": base64.b64decode(response["SecretBinary"]).decode("utf-8")}
    except ClientError as exc:
        error_code = exc.response["Error"]["Code"]
        logger.error(json.dumps({
            "action": "get_secret_failed",
            "error_code": error_code,
            "secret_arn": secret_arn,
        }))
        raise RuntimeError(f"Failed to retrieve secret: {error_code}") from exc


def invalidate_secret_cache(secret_arn: str | None = None):
    """Force cache invalidation — call after secret rotation."""
    get_secret.cache_clear()
    logger.info("Secret cache cleared")
