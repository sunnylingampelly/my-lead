# Redis (ElastiCache Valkey) for the shared rate limits, and MariaDB (RDS) for tenants, domains,
# configuration sets, jobs and one row per email. Both private, encrypted, TLS only (enable_vpc_stack only).

# ---- Redis ---------------------------------------------------------------------------------------
resource "aws_elasticache_subnet_group" "main" {
  count      = local.vpc_count
  name       = var.name
  subnet_ids = aws_subnet.private[*].id
}

resource "aws_elasticache_replication_group" "main" {
  count                      = local.vpc_count
  replication_group_id       = "${var.name}-${var.environment}"
  description                = "Lead Orbit email rate limits"
  engine                     = "valkey"
  engine_version             = "8.0"
  node_type                  = var.redis_node_type
  num_cache_clusters         = var.redis_nodes
  automatic_failover_enabled = var.redis_nodes > 1
  multi_az_enabled           = var.redis_nodes > 1
  port                       = 6379
  subnet_group_name          = aws_elasticache_subnet_group.main[0].name
  security_group_ids         = [aws_security_group.redis[0].id]
  at_rest_encryption_enabled = true
  transit_encryption_enabled = true
  auth_token                 = random_password.redis.result
  apply_immediately          = true

  tags = {
    Name    = "${var.name}-redis"
    Purpose = "Sending rate limits shared by all service tasks - SES account and per organization"
  }
}

# ---- MariaDB -------------------------------------------------------------------------------------
resource "aws_db_subnet_group" "main" {
  count      = local.vpc_count
  name       = var.name
  subnet_ids = aws_subnet.private[*].id
}

resource "aws_db_parameter_group" "mariadb" {
  count  = local.vpc_count
  name   = "${var.name}-mariadb114"
  family = "mariadb11.4"

  parameter {
    name  = "require_secure_transport"
    value = "1"
  }
  parameter {
    name  = "character_set_server"
    value = "utf8mb4"
  }
  parameter {
    name  = "collation_server"
    value = "utf8mb4_unicode_ci"
  }
}

resource "aws_db_instance" "main" {
  count                      = local.vpc_count
  identifier                 = "${var.name}-${var.environment}"
  engine                     = "mariadb"
  engine_version             = "11.4"
  instance_class             = var.db_instance_class
  allocated_storage          = var.db_allocated_gb
  max_allocated_storage      = var.db_max_allocated_gb
  storage_type               = "gp3"
  storage_encrypted          = true
  db_name                    = "leadorbit_mail"
  username                   = "mailsvc"
  password                   = random_password.db.result
  multi_az                   = var.db_multi_az
  db_subnet_group_name       = aws_db_subnet_group.main[0].name
  vpc_security_group_ids     = [aws_security_group.db[0].id]
  parameter_group_name       = aws_db_parameter_group.mariadb[0].name
  backup_retention_period    = 7
  auto_minor_version_upgrade = true
  deletion_protection        = var.db_deletion_protection
  skip_final_snapshot        = false
  final_snapshot_identifier  = "${var.name}-${var.environment}-final"
  copy_tags_to_snapshot      = true
  publicly_accessible        = false

  tags = {
    Name    = "${var.name}-db"
    Purpose = "Email service database - tenants - domains - configuration sets - jobs - one row per email"
  }
}
