"""
X-Ray tracing decorator for Lambda functions.
"""

import functools
import logging

from aws_xray_sdk.core import xray_recorder

logger = logging.getLogger(__name__)


def traced(subsegment_name: str = None):
    """
    Decorator that wraps a function in an X-Ray subsegment.
    Usage:
        @traced("my_operation")
        def my_function(...):
    """
    def decorator(func):
        name = subsegment_name or func.__name__

        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            with xray_recorder.in_subsegment(name) as subsegment:
                try:
                    result = func(*args, **kwargs)
                    if subsegment:
                        subsegment.put_annotation("success", True)
                    return result
                except Exception as exc:
                    if subsegment:
                        subsegment.put_annotation("success", False)
                        subsegment.add_exception(exc, fatal=True)
                    raise
        return wrapper
    return decorator


def add_annotation(key: str, value):
    """Add an X-Ray annotation to the current segment."""
    try:
        segment = xray_recorder.current_segment()
        if segment:
            segment.put_annotation(key, str(value))
    except Exception:
        pass  # Never let tracing failures break the main flow


def add_metadata(key: str, value, namespace: str = "default"):
    """Add X-Ray metadata (not indexed, but visible in traces)."""
    try:
        segment = xray_recorder.current_segment()
        if segment:
            segment.put_metadata(key, value, namespace)
    except Exception:
        pass
