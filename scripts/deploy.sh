#!/usr/bin/env bash
# Full deploy: package Lambda, then run Terraform apply.
# Usage: ./scripts/deploy.sh [environment] [aws-profile]
# Example: ./scripts/deploy.sh prod my-aws-profile

set -euo pipefail

ENVIRONMENT="${1:-dev}"
AWS_PROFILE="${2:-default}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

export AWS_PROFILE="$AWS_PROFILE"

echo "==> Deploying to environment: $ENVIRONMENT"
echo "==> AWS Profile: $AWS_PROFILE"

# Step 1: Package Lambda
echo ""
echo "── Step 1: Package Lambda ──"
"$SCRIPT_DIR/package_lambda.sh"

# Step 2: Terraform init
echo ""
echo "── Step 2: Terraform Init ──"
cd "$PROJECT_ROOT"
terraform init -upgrade

# Step 3: Terraform validate
echo ""
echo "── Step 3: Terraform Validate ──"
terraform validate

# Step 4: Terraform plan
echo ""
echo "── Step 4: Terraform Plan ──"
terraform plan \
  -var="environment=$ENVIRONMENT" \
  -out="$PROJECT_ROOT/.build/tfplan"

# Step 5: Confirm before apply
echo ""
read -r -p "Apply the plan? [y/N] " confirm
if [[ "$confirm" != "y" && "$confirm" != "Y" ]]; then
  echo "Aborted."
  exit 0
fi

# Step 6: Terraform apply
echo ""
echo "── Step 6: Terraform Apply ──"
terraform apply "$PROJECT_ROOT/.build/tfplan"

echo ""
echo "==> Deploy complete."
terraform output
