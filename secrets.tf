# ─────────────────────────────────────────────
# Secrets Manager
# ─────────────────────────────────────────────

resource "aws_secretsmanager_secret" "app_secrets" {
  name                    = "${local.name_prefix}/app-secrets"
  description             = "Application secrets for ${local.name_prefix}"
  kms_key_id              = aws_kms_key.s3.arn
  recovery_window_in_days = 30

  tags = {
    Name = "${local.name_prefix}-app-secrets"
  }
}

resource "aws_secretsmanager_secret_version" "app_secrets" {
  secret_id = aws_secretsmanager_secret.app_secrets.id

  # Replace these placeholder values before deploying
  secret_string = jsonencode({
    api_key          = "REPLACE_WITH_REAL_API_KEY"
    allowed_file_types = "pdf,png,jpg,jpeg,docx,xlsx"
    max_file_size_mb = "10"
    notification_email = "REPLACE_WITH_NOTIFICATION_EMAIL"
  })

  lifecycle {
    ignore_changes = [secret_string]
  }
}
