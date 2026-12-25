# Postgres 16 with pgvector (RDS supports the extension; 0001 creates it). The
# app needs Postgres itself, not a key-value store: pgvector search, full-text
# search, the triggers that protect published articles, and partial unique
# indexes that keep runs single-flight. Not Aurora Serverless: the worker and
# the tick would keep it from pausing, at a higher floor price.

resource "random_password" "db" {
  length  = 32
  special = false
}

resource "aws_db_subnet_group" "db" {
  name       = var.name
  subnet_ids = aws_subnet.private[*].id
}

resource "aws_security_group" "db" {
  name   = "${var.name}-db"
  vpc_id = aws_vpc.main.id
  ingress {
    description     = "the API Lambda and the ECS tasks"
    from_port       = 5432
    to_port         = 5432
    protocol        = "tcp"
    security_groups = [aws_security_group.lambda.id, aws_security_group.tasks.id]
  }
}

# Terse drops the DETAIL line, which quotes the row an error is about: a
# reader's address, or every column of it. docker-compose.prod.yml does the same.
resource "aws_db_parameter_group" "db" {
  name   = var.name
  family = "postgres16"
  parameter {
    name  = "log_error_verbosity"
    value = "terse"
  }
}

resource "aws_db_instance" "db" {
  identifier                 = var.name
  engine                     = "postgres"
  engine_version             = "16"
  instance_class             = var.db_instance_class
  allocated_storage          = 20
  max_allocated_storage      = 100
  storage_type               = "gp3"
  storage_encrypted          = true
  db_name                    = "youth"
  username                   = "youth"
  password                   = random_password.db.result
  db_subnet_group_name       = aws_db_subnet_group.db.name
  vpc_security_group_ids     = [aws_security_group.db.id]
  parameter_group_name       = aws_db_parameter_group.db.name
  publicly_accessible        = false
  backup_retention_period    = 7
  deletion_protection        = true
  skip_final_snapshot        = false
  final_snapshot_identifier  = "${var.name}-final"
  auto_minor_version_upgrade = true
}

locals {
  # ssl=require: RDS for Postgres 15+ refuses unencrypted connections.
  database_url = "postgresql+asyncpg://youth:${random_password.db.result}@${aws_db_instance.db.address}:5432/youth?ssl=require"
}
