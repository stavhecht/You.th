# EventBridge Scheduler, in place of the compose API's timer and n8n.

data "aws_iam_policy_document" "scheduler_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["scheduler.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "scheduler" {
  name               = "${var.name}-scheduler"
  assume_role_policy = data.aws_iam_policy_document.scheduler_assume.json
}

resource "aws_iam_role_policy" "scheduler" {
  role = aws_iam_role.scheduler.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["lambda:InvokeFunction"]
        Resource = [aws_lambda_function.api.arn]
      },
      {
        Effect   = "Allow"
        Action   = ["ecs:RunTask"]
        Resource = ["arn:aws:ecs:${var.region}:${data.aws_caller_identity.current.account_id}:task-definition/${local.ops_family}:*"]
      },
      {
        Effect   = "Allow"
        Action   = ["iam:PassRole"]
        Resource = [aws_iam_role.task_execution.arn, aws_iam_role.worker.arn]
      },
    ]
  })
}

# Queues due collection runs, prunes, and starts the worker for waiting work
# (serverless/tick.py). Its interval is how long a retry or a stranded run can
# wait; work a reviewer queues starts at once.
resource "aws_scheduler_schedule" "tick" {
  name                = "${var.name}-tick"
  schedule_expression = "rate(${var.tick_minutes} minutes)"
  flexible_time_window {
    mode = "OFF"
  }
  target {
    arn      = aws_lambda_function.api.arn
    role_arn = aws_iam_role.scheduler.arn
    input    = jsonencode({ tick = true })
    retry_policy {
      maximum_retry_attempts = 0 # the next tick is the retry
    }
  }
}

resource "aws_scheduler_schedule" "weekly_research" {
  name                = "${var.name}-weekly-research"
  schedule_expression = "cron(0 6 ? * MON *)"
  flexible_time_window {
    mode = "OFF"
  }
  target {
    arn      = aws_lambda_function.api.arn
    role_arn = aws_iam_role.scheduler.arn
    input    = jsonencode({ job = "weekly_research" })
  }
}

# scripts.prune_contacts on the ops image, through the RunTask API directly
# (a universal target, whose input is the RunTask request).
resource "aws_scheduler_schedule" "prune_contacts" {
  count               = var.contact_retention_days == null ? 0 : 1
  name                = "${var.name}-prune-contacts"
  schedule_expression = "cron(0 4 ? * SUN *)"
  flexible_time_window {
    mode = "OFF"
  }
  target {
    arn      = "arn:aws:scheduler:::aws-sdk:ecs:runTask"
    role_arn = aws_iam_role.scheduler.arn
    input = jsonencode({
      Cluster        = aws_ecs_cluster.main.arn
      TaskDefinition = local.ops_family
      LaunchType     = "FARGATE"
      NetworkConfiguration = {
        AwsvpcConfiguration = {
          Subnets        = aws_subnet.private[*].id
          SecurityGroups = [aws_security_group.tasks.id]
          AssignPublicIp = "DISABLED"
        }
      }
      Overrides = {
        ContainerOverrides = [{
          Name    = "ops"
          Command = ["python", "-m", "scripts.prune_contacts", "--days", tostring(var.contact_retention_days), "--apply"]
        }]
      }
    })
  }
}
