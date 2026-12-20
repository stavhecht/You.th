output "region" {
  value = var.region
}

output "site_url" {
  value = local.site_url
}

output "api_url" {
  value = "${local.api_url}/api"
}

output "app_repository" {
  value = aws_ecr_repository.app.repository_url
}

output "ops_repository" {
  value = aws_ecr_repository.ops.repository_url
}

# Runs `scripts.migrate` (the ops task's default command). For another script,
# add: --overrides '{"containerOverrides":[{"name":"ops","command":["python","-m","scripts.seed_admin","--email","you@example.com","--name","Your Name","--random-password"]}]}'
output "ops_run_command" {
  value = join(" ", [
    "aws ecs run-task --region ${var.region}",
    "--cluster ${aws_ecs_cluster.main.name} --task-definition ${local.ops_family}",
    "--launch-type FARGATE",
    "--network-configuration 'awsvpcConfiguration={subnets=[${join(",", aws_subnet.private[*].id)}],securityGroups=[${aws_security_group.tasks.id}],assignPublicIp=DISABLED}'",
  ])
}
