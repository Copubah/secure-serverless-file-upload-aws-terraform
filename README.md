# Secure File Upload System

Terraform-managed AWS infrastructure for secure, serverless file uploads. The deployed path uses API Gateway and Lambda to issue presigned S3 URLs, lets clients upload directly to S3, then processes S3 object-created events to update file metadata in DynamoDB.

## Architecture

```mermaid
flowchart LR
    client["Client application"]
    waf["AWS WAF<br/>managed rules, SQLi rules<br/>rate limit, body size limit"]
    api["API Gateway HTTP API<br/>POST /upload<br/>GET /files<br/>GET /files/:file_id"]
    lambda["Lambda file processor<br/>Python 3.12, arm64<br/>X-Ray enabled"]
    secrets["Secrets Manager<br/>allowed types, max size<br/>notification settings"]
    ddb["DynamoDB file metadata<br/>PK: file_id<br/>SK: uploaded_at<br/>GSI: UserIdIndex"]
    s3["S3 upload bucket<br/>private, versioned<br/>KMS encrypted"]
    kmsS3["KMS key<br/>S3 and secrets"]
    kmsDdb["KMS key<br/>DynamoDB"]
    dlq["SQS dead letter queue"]
    cw["CloudWatch<br/>logs, dashboard, alarms"]
    sns["SNS email alerts"]

    client -->|API requests| waf
    waf --> api
    api -->|AWS proxy integration| lambda
    lambda -->|read validation config| secrets
    lambda -->|create pending metadata| ddb
    lambda -->|return presigned PUT/GET URL| client
    client -->|direct upload using presigned URL| s3
    s3 -->|ObjectCreated event| lambda
    lambda -->|mark uploaded, save size and etag| ddb
    lambda -.failed async events.-> dlq
    lambda --> cw
    api --> cw
    waf --> cw
    cw -->|alarms| sns
    s3 -.encrypted with.-> kmsS3
    secrets -.encrypted with.-> kmsS3
    ddb -.encrypted with.-> kmsDdb
```

## Request Flow

1. A client calls `POST /upload` with file metadata.
2. Lambda validates the request against the configured file types and size limit from Secrets Manager.
3. Lambda creates a `pending` metadata record in DynamoDB and returns a short-lived presigned S3 PUT URL.
4. The client uploads the file directly to the private S3 bucket.
5. S3 emits an `ObjectCreated` event to the same Lambda function.
6. Lambda updates the DynamoDB record to `uploaded` and stores object details such as size, ETag, and processing timestamp.
7. Clients can call `GET /files` to list a user's files or `GET /files/{file_id}?uploaded_at=...` to retrieve metadata plus a presigned download URL.

## AWS Resources

- API Gateway HTTP API with routes for upload initiation, file lookup, and file listing.
- AWS WAF Web ACL with common managed rules, known bad inputs, SQL injection rules, per-IP rate limiting, and request body size enforcement.
- Lambda function packaged from `lambda/`, with reserved concurrency, X-Ray tracing, and an SQS dead letter queue.
- S3 bucket with public access blocked, versioning enabled, TLS-only bucket policy, KMS encryption, and lifecycle transitions to Standard-IA and Glacier.
- DynamoDB metadata table with on-demand billing, point-in-time recovery, TTL support, KMS encryption, and `UserIdIndex`.
- Secrets Manager secret for application-level validation settings.
- IAM role and least-privilege policy scoped to the stack resources.
- CloudWatch log groups, metric alarms, dashboard, WAF logs, and SNS email notifications.

## Repository Layout

```text
.
|-- main.tf                 # Core Terraform resources: KMS, S3, DynamoDB, Lambda, API Gateway
|-- iam.tf                  # Lambda execution role and permissions
|-- waf.tf                  # Regional WAF rules and API association
|-- cloudwatch.tf           # Logs, alarms, dashboard, SNS notifications
|-- secrets.tf              # Secrets Manager secret and initial placeholders
|-- variables.tf            # Terraform input variables
|-- outputs.tf              # Terraform outputs
|-- terraform.tfvars.example
|-- lambda/                 # Deployed Lambda handler and helpers
|-- api/                    # Optional FastAPI local development API
|-- scripts/
|   |-- package_lambda.sh
|   `-- deploy.sh
```

## Prerequisites

- Terraform `>= 1.5.0`
- AWS CLI credentials for the target account
- Python 3.12 for Lambda packaging
- An email address for alarm notifications
- A globally unique S3 bucket name

## Configuration

Create a local Terraform variables file:

```bash
cp terraform.tfvars.example terraform.tfvars
```

Then update at least:

- `s3_bucket_name`: globally unique bucket name.
- `alarm_email`: email address that should receive CloudWatch alarm notifications.
- `allowed_origins`: explicit browser origins for production deployments.
- `waf_rate_limit` and `max_file_size_bytes`: request protection limits.
- `tags`: ownership, cost, and environment metadata.

After the first deploy, replace the placeholder values in the created Secrets Manager secret:

```json
{
  "api_key": "REPLACE_WITH_REAL_API_KEY",
  "allowed_file_types": "pdf,png,jpg,jpeg,docx,xlsx",
  "max_file_size_mb": "10",
  "notification_email": "REPLACE_WITH_NOTIFICATION_EMAIL"
}
```

Terraform ignores future secret value changes, so rotate and manage the secret value through AWS Secrets Manager after creation.

## Deploy

Use the deployment script:

```bash
./scripts/deploy.sh prod default
```

Or run Terraform manually:

```bash
terraform init
terraform validate
terraform plan -out .build/tfplan
terraform apply .build/tfplan
```

The stack outputs the API endpoint, S3 bucket name, DynamoDB table name, Lambda function identifiers, DLQ URL, KMS key ARNs, WAF ARN, SNS topic ARN, and CloudWatch dashboard URL.

## API Usage

Request an upload URL:

```bash
curl -X POST "$API_ENDPOINT/upload" \
  -H "Content-Type: application/json" \
  -d '{
    "filename": "report.pdf",
    "content_type": "application/pdf",
    "file_size_bytes": 1048576,
    "user_id": "user-123"
  }'
```

Upload the file directly to S3:

```bash
curl -X PUT "$UPLOAD_URL" \
  -H "Content-Type: application/pdf" \
  --data-binary "@report.pdf"
```

List files for a user:

```bash
curl "$API_ENDPOINT/files?user_id=user-123&limit=20"
```

Get file metadata and a download URL:

```bash
curl "$API_ENDPOINT/files/$FILE_ID?uploaded_at=$UPLOADED_AT"
```

## Local API Development

The `api/` directory contains an optional FastAPI implementation for local development and testing against the same S3 and DynamoDB data model.

```bash
cd api
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
export AWS_REGION=us-east-1
export S3_BUCKET_NAME=your-bucket
export DYNAMODB_TABLE_NAME=secure-file-upload-prod-file-metadata
uvicorn main:app --reload
```

The local API exposes routes under `/api/v1`, for example `POST /api/v1/upload`.

## Security Controls

- Clients never receive direct AWS credentials.
- Files are uploaded through short-lived presigned URLs.
- S3 public access is blocked and non-TLS requests are denied.
- S3 objects, DynamoDB records, SNS, SQS, and application secrets are encrypted.
- Lambda permissions are scoped to the specific bucket, table, secret, KMS keys, and DLQ.
- WAF filters common exploit patterns, SQL injection attempts, oversized request bodies, and abusive IP request rates.
- Production FastAPI docs are disabled when `ENVIRONMENT=prod`.

## Operations

- CloudWatch dashboard tracks Lambda invocations, errors, throttles, duration, API Gateway errors, and WAF blocked requests.
- Alarms notify the configured SNS email subscription for Lambda errors, high duration, throttles, DLQ messages, API 5xx errors, and elevated WAF blocks.
- Failed asynchronous Lambda processing can be inspected from the SQS dead letter queue.
- S3 lifecycle rules transition objects to cheaper storage classes and expire old noncurrent versions.

## Notes

- The S3 bucket has `prevent_destroy = true`; removing it requires an intentional Terraform change.
- The included Terraform backend block is commented out. Configure remote state before using this in a shared environment.
- `allowed_origins` defaults to `["*"]`; set explicit origins before production use.
