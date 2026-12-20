# The app's environment, shared by the API Lambda and the ECS tasks.
#
# Secrets reach the ECS tasks from Secrets Manager. The Lambda gets them as
# environment variables, encrypted at rest but readable by anyone allowed
# lambda:GetFunctionConfiguration.
# shortcut: fetch them from Secrets Manager at Lambda start if that audience is
# wider than the people who hold the AWS account.

resource "random_password" "jwt" {
  length  = 64
  special = false
}

locals {
  site_url = var.site_url != "" ? var.site_url : "https://${var.amplify_branch}.${aws_amplify_app.site.default_domain}"

  plain_env = merge({
    ENVIRONMENT                = "production"
    DEPLOYMENT                 = "serverless"
    LLM_PROVIDER               = "bedrock"
    EMBEDDING_PROVIDER         = "bedrock"
    EXTRACTION_MODEL           = "anthropic.claude-sonnet-5-5"
    SYNTHESIS_MODEL            = "anthropic.claude-sonnet-5-5"
    LIGHT_MODEL                = "anthropic.claude-haiku-5-5"
    PUBLIC_SITE_URL            = local.site_url
    CORS_ORIGINS               = local.site_url
    CONTACT_NOTIFY_TO          = var.contact_notify_to
    WORKER_ECS_CLUSTER         = aws_ecs_cluster.main.name
    WORKER_ECS_TASK_DEFINITION = local.worker_family
    WORKER_ECS_SUBNETS         = join(",", aws_subnet.private[*].id)
    WORKER_ECS_SECURITY_GROUPS = aws_security_group.tasks.id
  }, var.settings)

  secret_env = merge({
    DATABASE_URL = local.database_url
    JWT_SECRET   = random_password.jwt.result
  }, var.secrets)

  # Names only, which are not secret: ECS needs them outside the sensitive map.
  secret_names = sort(concat(["DATABASE_URL", "JWT_SECRET"], nonsensitive(keys(var.secrets))))
}

resource "aws_secretsmanager_secret" "app" {
  name                    = "${var.name}/app"
  recovery_window_in_days = 7
}

resource "aws_secretsmanager_secret_version" "app" {
  secret_id     = aws_secretsmanager_secret.app.id
  secret_string = jsonencode(local.secret_env)
}
