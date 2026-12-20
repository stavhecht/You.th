# Two images, one tag (infra/push-images.sh): "app" serves the API (Lambda) and
# runs the worker (ECS); "ops" adds scripts/ for migrations and maintenance.

resource "aws_ecr_repository" "app" {
  name                 = "${var.name}-app"
  image_tag_mutability = "IMMUTABLE"
  image_scanning_configuration {
    scan_on_push = true
  }
}

resource "aws_ecr_repository" "ops" {
  name                 = "${var.name}-ops"
  image_tag_mutability = "IMMUTABLE"
  image_scanning_configuration {
    scan_on_push = true
  }
}

resource "aws_ecr_lifecycle_policy" "keep_recent" {
  for_each   = { app = aws_ecr_repository.app.name, ops = aws_ecr_repository.ops.name }
  repository = each.value
  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "keep the last 10 images"
      selection    = { tagStatus = "any", countType = "imageCountMoreThan", countNumber = 10 }
      action       = { type = "expire" }
    }]
  })
}

locals {
  app_image = "${aws_ecr_repository.app.repository_url}:${var.image_tag}"
  ops_image = "${aws_ecr_repository.ops.repository_url}:${var.image_tag}"
}
