# A VPC of its own: public subnets (NAT, nothing else), private subnets for everything else.
# The Lead Orbit API reaches the service through VPC peering (optional, see variables).
# Everything here exists only when enable_vpc_stack is true.

locals {
  vpc = var.enable_vpc_stack
}

data "aws_availability_zones" "available" {
  count = local.vpc ? 1 : 0
  state = "available"
}

locals {
  azs             = local.vpc ? slice(try(data.aws_availability_zones.available[0].names, []), 0, var.az_count) : []
  az_count        = local.vpc ? var.az_count : 0
  public_subnets  = [for i, _ in local.azs : cidrsubnet(var.vpc_cidr, 8, i)]
  private_subnets = [for i, _ in local.azs : cidrsubnet(var.vpc_cidr, 4, i + 1)]
  nat_count       = local.vpc ? (var.single_nat_gateway ? 1 : var.az_count) : 0
  peering         = local.vpc && var.peer_vpc_id != ""
}

resource "aws_vpc" "main" {
  count                = local.vpc ? 1 : 0
  cidr_block           = var.vpc_cidr
  enable_dns_support   = true
  enable_dns_hostnames = true
  tags                 = { Name = var.name }
}

resource "aws_internet_gateway" "main" {
  count  = local.vpc ? 1 : 0
  vpc_id = aws_vpc.main[0].id
  tags   = { Name = var.name }
}

resource "aws_subnet" "public" {
  count             = local.az_count
  vpc_id            = aws_vpc.main[0].id
  cidr_block        = local.public_subnets[count.index]
  availability_zone = local.azs[count.index]
  tags              = { Name = "${var.name}-public-${local.azs[count.index]}" }
}

resource "aws_subnet" "private" {
  count             = local.az_count
  vpc_id            = aws_vpc.main[0].id
  cidr_block        = local.private_subnets[count.index]
  availability_zone = local.azs[count.index]
  tags              = { Name = "${var.name}-private-${local.azs[count.index]}" }
}

resource "aws_route_table" "public" {
  count  = local.vpc ? 1 : 0
  vpc_id = aws_vpc.main[0].id
  tags   = { Name = "${var.name}-public" }
}

resource "aws_route" "public_internet" {
  count                  = local.vpc ? 1 : 0
  route_table_id         = aws_route_table.public[0].id
  destination_cidr_block = "0.0.0.0/0"
  gateway_id             = aws_internet_gateway.main[0].id
}

resource "aws_route_table_association" "public" {
  count          = local.az_count
  subnet_id      = aws_subnet.public[count.index].id
  route_table_id = aws_route_table.public[0].id
}

resource "aws_eip" "nat" {
  count  = local.nat_count
  domain = "vpc"
  tags   = { Name = "${var.name}-nat-${count.index}" }
}

resource "aws_nat_gateway" "main" {
  count         = local.nat_count
  allocation_id = aws_eip.nat[count.index].id
  subnet_id     = aws_subnet.public[count.index].id
  tags          = { Name = "${var.name}-${count.index}" }
  depends_on    = [aws_internet_gateway.main]
}

resource "aws_route_table" "private" {
  count  = local.az_count
  vpc_id = aws_vpc.main[0].id
  tags   = { Name = "${var.name}-private-${local.azs[count.index]}" }
}

resource "aws_route" "private_nat" {
  count                  = local.az_count
  route_table_id         = aws_route_table.private[count.index].id
  destination_cidr_block = "0.0.0.0/0"
  nat_gateway_id         = aws_nat_gateway.main[var.single_nat_gateway ? 0 : count.index].id
}

resource "aws_route_table_association" "private" {
  count          = local.az_count
  subnet_id      = aws_subnet.private[count.index].id
  route_table_id = aws_route_table.private[count.index].id
}

# S3 traffic (recipient files) stays off the NAT gateway: free gateway endpoint.
resource "aws_vpc_endpoint" "s3" {
  count             = local.vpc ? 1 : 0
  vpc_id            = aws_vpc.main[0].id
  service_name      = "com.amazonaws.${var.region}.s3"
  vpc_endpoint_type = "Gateway"
  route_table_ids   = aws_route_table.private[*].id
  tags              = { Name = "${var.name}-s3" }
}

# ---- Peering with the Lead Orbit VPC -------------------------------------------------------------
resource "aws_vpc_peering_connection" "leadorbit" {
  count       = local.peering ? 1 : 0
  vpc_id      = aws_vpc.main[0].id
  peer_vpc_id = var.peer_vpc_id
  auto_accept = true
  tags        = { Name = "${var.name}-to-leadorbit" }
}

resource "aws_route" "to_peer" {
  count                     = local.peering ? var.az_count : 0
  route_table_id            = aws_route_table.private[count.index].id
  destination_cidr_block    = var.peer_vpc_cidr
  vpc_peering_connection_id = aws_vpc_peering_connection.leadorbit[0].id
}

resource "aws_route" "from_peer" {
  count                     = local.peering ? length(var.peer_route_table_ids) : 0
  route_table_id            = var.peer_route_table_ids[count.index]
  destination_cidr_block    = var.vpc_cidr
  vpc_peering_connection_id = aws_vpc_peering_connection.leadorbit[0].id
}
