"""
FastAPI application — acts as a local development proxy and
can also be deployed as a Lambda function via Mangum.
"""

import logging
import os
from contextlib import asynccontextmanager

import boto3
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from routers.upload import router as upload_router

logger = logging.getLogger(__name__)
logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO"),
    format='{"time": "%(asctime)s", "level": "%(levelname)s", "logger": "%(name)s", "message": "%(message)s"}',
)

ENVIRONMENT = os.environ.get("ENVIRONMENT", "dev")
API_VERSION = "1.0.0"


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info(f"Starting {app.title} v{API_VERSION} [{ENVIRONMENT}]")
    yield
    logger.info("Shutting down")


app = FastAPI(
    title="Secure File Upload API",
    version=API_VERSION,
    description="Production-grade serverless file upload system",
    docs_url="/docs" if ENVIRONMENT != "prod" else None,  # disable Swagger in prod
    redoc_url="/redoc" if ENVIRONMENT != "prod" else None,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=os.environ.get("ALLOWED_ORIGINS", "*").split(","),
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "X-Api-Key"],
)

app.include_router(upload_router, prefix="/api/v1")


@app.get("/health")
async def health_check():
    return {"status": "healthy", "version": API_VERSION, "environment": ENVIRONMENT}


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.exception(f"Unhandled exception on {request.method} {request.url.path}")
    return JSONResponse(
        status_code=500,
        content={"error": "Internal server error"},
    )


# Mangum adapter for Lambda deployment (optional)
try:
    from mangum import Mangum
    handler = Mangum(app, lifespan="off")
except ImportError:
    pass  # Mangum not required for local dev
