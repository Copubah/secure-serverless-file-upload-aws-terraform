#!/usr/bin/env bash
# Package Lambda function with dependencies into a zip file.
# Run from the project root: ./scripts/package_lambda.sh

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
LAMBDA_DIR="$PROJECT_ROOT/lambda"
BUILD_DIR="$PROJECT_ROOT/.build"
ZIP_FILE="$BUILD_DIR/lambda.zip"

echo "==> Cleaning build directory"
rm -rf "$BUILD_DIR"
mkdir -p "$BUILD_DIR"

echo "==> Installing Lambda dependencies"
pip install \
  --quiet \
  --target "$BUILD_DIR/package" \
  --requirement "$LAMBDA_DIR/requirements.txt" \
  --platform manylinux2014_aarch64 \
  --implementation cp \
  --python-version 3.12 \
  --only-binary=:all:

echo "==> Copying Lambda source"
cp -r "$LAMBDA_DIR"/* "$BUILD_DIR/package/"

echo "==> Creating zip archive"
cd "$BUILD_DIR/package"
zip -r "$ZIP_FILE" . -x "*.pyc" -x "*/__pycache__/*" -x "*.dist-info/*"

echo "==> Done: $ZIP_FILE ($(du -sh "$ZIP_FILE" | cut -f1))"
