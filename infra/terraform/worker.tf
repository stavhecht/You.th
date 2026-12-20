# The worker: `python -m app.pipeline.runner --drain` as a Fargate task, started
# by the API when it queues work and by the tick for anything still waiting. It
# exits when nothing is left to claim, so it costs only while it works. "ops" is
# the same shape on the maintenance image, run by hand (outputs.tf) or on a
# schedule (schedules.tf).

locals {
  worker_family = "${var.name}-worker"
  ops_family    = "${var.name}-ops"
}

resource "aws_ecs_cluster" "main" {
  name = var.name
}

resource "aws_security_group" "tasks" {
  name   = "${var.name}-tasks"
  vpc_id = aws_vpc.main.id
  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_cloudwatch_log_group" "tasks" {
  name              = "/ecs/${var.name}"
  retention_in_days = var.log_retention_days
}

data "aws_iam_policy_document" "tasks_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }
  }
}

# Pulls the image, writes logs, reads the app secret.
resource "aws_iam_role" "task_execution" {
  name               = "${var.name}-task-execution"
  assume_role_policy = data.aws_iam_policy_document.tasks_assume.json
}

resource "aws_iam_role_policy_attachment" "task_execution" {
  role       = aws_iam_role.task_execution.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

resource "aws_iam_role_policy" "task_execution_secret" {
  role = aws_iam_role.task_execution.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["secretsmanager:GetSecretValue"]
      Resource = [aws_secretsmanager_secret.app.arn]
    }]
  })
}

# What the app itself calls: Claude through Bedrock, and Titan for embeddings.
resource "aws_iam_role" "worker" {
  name               = "${var.name}-worker"
  assume_role_policy = data.aws_iam_policy_document.tasks_assume.json
}

resource "aws_iam_role_policy" "worker_bedrock" {
  role = aws_iam_role.worker.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        # Claude in Amazon Bedrock (the Mantle endpoint the SDK's
        # AsyncAnthropicBedrockMantle calls). Narrow to the model ARNs once
        # the account has them.
        Effect   = "Allow"
        Action   = ["bedrock-mantle:CreateInference"]
        Resource = ["*"]
      },
      {
        Effect   = "Allow"
        Action   = ["bedrock:InvokeModel"]
        Resource = ["arn:aws:bedrock:${var.region}::foundation-model/amazon.titan-embed-text-v2:0"]
      },
    ]
  })
}

locals {
  task_environment = [for name, value in local.plain_env : { name = name, value = value }]
  task_secrets = [
    for name in local.secret_names : { name = name, valueFrom = "${aws_secretsmanager_secret.app.arn}:${name}::" }
  ]
  task_logs = {
    logDriver = "awslogs"
    options = {
      awslogs-group         = aws_cloudwatch_log_group.tasks.name
      awslogs-region        = var.region
      awslogs-stream-prefix = "task"
    }
  }
}

resource "aws_ecs_task_definition" "worker" {
  family                   = local.worker_family
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = var.worker_cpu
  memory                   = var.worker_memory
  execution_role_arn       = aws_iam_role.task_execution.arn
  task_role_arn            = aws_iam_role.worker.arn
  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "ARM64"
  }
  volume {
    name = "tmp"
  }
  container_definitions = jsonencode([{
    name                   = "worker"
    image                  = local.app_image
    essential              = true
    command                = ["python", "-m", "app.pipeline.runner", "--drain"]
    environment            = concat(local.task_environment, [{ name = "AWS_REGION", value = var.region }])
    secrets                = local.task_secrets
    readonlyRootFilesystem = true
    mountPoints            = [{ sourceVolume = "tmp", containerPath = "/tmp" }]
    # The most Fargate allows. A run in flight when the task is stopped is
    # recovered by the stale sweep, like a killed compose worker.
    stopTimeout      = 120
    logConfiguration = local.task_logs
  }])
}

resource "aws_ecs_task_definition" "ops" {
  family                   = local.ops_family
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = 512
  memory                   = 1024
  execution_role_arn       = aws_iam_role.task_execution.arn
  # The worker's role: reembed_sources calls Titan.
  task_role_arn = aws_iam_role.worker.arn
  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "ARM64"
  }
  container_definitions = jsonencode([{
    name             = "ops"
    image            = local.ops_image
    essential        = true
    command          = ["python", "-m", "scripts.migrate"]
    environment      = concat(local.task_environment, [{ name = "AWS_REGION", value = var.region }])
    secrets          = local.task_secrets
    logConfiguration = local.task_logs
  }])
}
