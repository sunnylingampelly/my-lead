# Lead Orbit email service (Java)

Sends large volumes of email (built for 1,000,000-recipient campaigns) through Amazon SES. Each Lead Orbit
organization is its own **SES tenant**, with its own sending domains and configuration sets. It runs next to the
Python API, which calls it; it is never public.

Stack: Java 21, Spring Boot 3.5, AWS SDK v2 (SES v2, S3, SQS, STS), AWS Lambda, Kafka, Redis, MariaDB with Flyway.

## Folder layout

| Folder | What it is |
|---|---|
| [contract/](contract/) | What the service and the Lambda agree on: the SQS job event, the Kafka records and the job events, plus the code that reads a recipient file. |
| [service/](service/) | The Spring Boot service: tenants, domains, configuration sets, the jobs API (the **producer**) and the senders (the **consumer**). |
| [splitter-lambda/](splitter-lambda/) | The AWS Lambda: SQS job event → read the file from S3 → one Kafka record per recipient. |
| [infrastructure/terraform/](infrastructure/terraform/) | Terraform for the whole AWS setup (see [Deploy to AWS](#deploy-to-aws)). |
| [Dockerfile](Dockerfile) | The service image (ARM64, for ECS Fargate). |

`mvn package` from this folder builds and tests all three parts. It produces `service/target/email-service-*.jar` and `splitter-lambda/target/email-splitter-lambda-*.jar`.

## How a campaign send works

```
 User sends a campaign in Lead Orbit
        │
        ▼
 Lead Orbit API ── 1. POST /v1/tenants/{org}/recipient-uploads ──► signed S3 URL
                ── 2. PUT recipients.jsonl straight to S3
                ── 3. POST /v1/tenants/{org}/jobs {recipientsS3Key, from, subject, html, ...}
                         ◄── job id: Lead Orbit stores it with its campaign
        │
        ▼   PRODUCER (this service): job saved PENDING, event sent
 SQS  leadorbit-email-campaign-jobs   {jobId, org, stream, bucket, key, startLine}   (standard queue)
        │                                attributes: jobId, organizationId, startLine
        ▼
 LAMBDA  leadorbit-email-splitter        reads the S3 file in batches of 2000 lines
        │   ├─ each batch ──► Kafka mail.send / mail.send.transactional  (one record per recipient)
        │   ├─ after each batch ──► Kafka mail.job-events  SPLIT_PROGRESS {line, count}
        │   ├─ time nearly up (15 min limit) ──► next piece back onto SQS from the line reached
        │   └─ end of file ──► mail.job-events  SPLIT_DONE {total}        → job SENDING
        ▼
 CONSUMER (this service, many instances)  batch of 500 records
        │   → insert/claim the rows in MariaDB (a row inserted = claimed; a repeat finds it there)
        │   → virtual threads, each waits for a Redis token (SES account rate AND the tenant's rate)
        │   → SES SendEmail (TenantName, ConfigurationSetName, tags)
        │   → settle rows in one batch, then ack Kafka
        │
        ├─ throttled / network error ──► SQS leadorbit-email-send-retries (30 s … 15 min) ──► back to Kafka
        ├─ SES paused the tenant     ──► job PAUSED, emails parked QUEUED, resume re-sends them
        └─ rejected                  ──► FAILED
 Every line has its row and none is open ──► job COMPLETED
```

### Why each piece is there

| Piece | Job |
|---|---|
| **S3** | Holds the recipient file (JSON lines). Lead Orbit uploads it with a signed URL, so a million rows never pass through an API. |
| **SQS (standard)** | `campaign-jobs` hands each job to the Lambda. A standard queue can deliver an event twice; the second reader only produces records the senders already have, and they are skipped. `send-retries` holds single emails for a delayed retry (Kafka cannot hold a record back for minutes; SQS `DelaySeconds` can). Both share **one dead-letter queue**, `dead-letters`, for anything that failed 5 times. |
| **Lambda** | Reads the file and fans it out to Kafka. It scales with the number of jobs, costs nothing when idle, and never touches the database. Big files are read in 15-minute pieces that pass the line number on through SQS. |
| **Kafka** | Holds a million small records and spreads them over many sender instances. Bulk and transactional mail have separate topics, so a login code never waits behind a campaign. |
| **MariaDB** | Source of truth: one row per email, created by the sender that first claims it. |
| **Redis** | Token buckets shared by all instances: the SES account rate (read from SES every 5 minutes) and each tenant's rate. One tenant's campaign cannot slow the others down. |

### Guarantees
- **At most once per address per job.** A record delivered twice finds its row already there. A repeated address in the file is stored `SKIPPED`.
- **Nothing is lost:**
  - A Lambda piece that fails is retried by SQS from its own start line. Records produced twice are harmless.
  - If the Lambda goes quiet for 16 minutes, the service sends the job's event again from the last line reported.
  - Retries lost in SQS or memory are re-queued after 20 minutes.
  - A row claimed and never settled becomes `UNKNOWN` and is **not** resent, because SES may already have sent it.
- **Pause, resume and cancel** work at any point:
  - While a job is paused, the Lambda keeps reading and the senders park the emails `QUEUED`; resume re-sends them.
  - After a cancel, what still arrives is stored `SKIPPED`.

## Tenants, domains, configuration sets

**Tenant** (`POST /v1/tenants`): one SES tenant (`leadorbit-{orgId}`) per organization.
- Suppression is tenant-scoped (bounces and complaints), so an address that bounced for one customer is not blocked for the others.
- A reputation policy (`none`, `standard` or `strict`) is applied to every resource the tenant owns.
- Pause and resume stop the organization at once (our own flag) and in SES (customer-managed status).
- `maxSendRate` caps the organization's emails per second.

**Domain** (`POST /v1/tenants/{org}/domains`):
- Creates an SES domain identity in the tenant.
- DKIM is **Easy DKIM** (2048-bit, rotated by SES) or **BYODKIM** (your selector and key). The private key goes to SES and is never stored.
- A custom **MAIL FROM** (`bounce.{domain}`) makes SPF align for DMARC.
- The response lists the exact DNS records to add. Verification is re-checked every 5 minutes, and `POST .../verify` checks now.
- A domain can belong to only one organization (SES identities are account-wide). Free-mail domains are refused.

**Configuration sets** (`/v1/tenants/{org}/configuration-sets`): every tenant gets `marketing` and `transactional`, and can add more (for example one per brand).

| Option | Marketing default | Transactional default |
|---|---|---|
| Suppression | bounces and complaints | bounces only |
| Give up delivering after | 4 h | 15 min |
| VDM engagement dashboard | on | off |
| VDM Guardian (optimized shared delivery) | on | on |
| Reputation metrics | on | on |
| TLS | optional (`REQUIRE` allowed) | optional |
| Dedicated IP pool | `MAIL_POOL_MARKETING` | `MAIL_POOL_TRANSACTIONAL` |
| Custom tracking domain + HTTPS policy | per set | per set |
| Mail Manager archive | `MAIL_ARCHIVE_ARN` | same |

`PATCH` changes only the fields you send, each through its own SES call. If `MAIL_EVENTS_SNS_TOPIC` is set, every set also publishes SES events to SNS. That is the hook for the analytics phase (SNS → SQS → consumer). `POST .../{name}/events` turns events on for sets created earlier.

## API (all routes need `X-Internal-Token`)

| Method | Path | |
|---|---|---|
| POST | `/v1/tenants` | `{organizationId, reputationPolicy?, maxSendRate?}`; safe to repeat |
| GET | `/v1/tenants/{org}` | tenant, SES status, reputation of every resource |
| PUT | `/v1/tenants/{org}/reputation-policy` | `{reputationPolicy}` |
| PUT | `/v1/tenants/{org}/rate` | `{maxSendRate}` |
| POST | `/v1/tenants/{org}/pause`, `/resume` | |
| GET/POST | `/v1/tenants/{org}/domains` | `{domain, dkimMode?, selector?, privateKey?, publicKey?, customMailFrom?, configSetName?}` |
| POST | `/v1/tenants/{org}/domains/{id}/verify` | re-check now |
| PUT | `/v1/tenants/{org}/domains/{id}/configuration-set` | default set for the domain |
| DELETE | `/v1/tenants/{org}/domains/{id}` | |
| GET/POST | `/v1/tenants/{org}/configuration-sets` | `{name, purpose, settings?}` |
| PATCH/DELETE | `/v1/tenants/{org}/configuration-sets/{name}` | |
| POST | `/v1/tenants/{org}/configuration-sets/{name}/events` | |
| POST | `/v1/tenants/{org}/recipient-uploads` | signed S3 PUT URL (1 hour) |
| POST | `/v1/tenants/{org}/jobs` | see below |
| GET | `/v1/tenants/{org}/jobs`, `/jobs/{id}` | progress: counts per status |
| POST | `/v1/tenants/{org}/jobs/{id}/pause`, `/resume`, `/cancel` | |

A job is created with `POST /v1/tenants/{org}/jobs`:

```json
{
  "idempotencyKey": "campaign-42-send-1",
  "externalRef": "campaign-42",
  "stream": "MARKETING",
  "configurationSet": "marketing",
  "fromAddress": "news@acme.in", "fromName": "Acme", "replyTo": "help@acme.in",
  "subject": "Hi {{first_name|there}}",
  "html": "<p>Hello {{first_name}}</p><a href=\"{{unsubscribe_url}}\">Unsubscribe</a>",
  "text": "Hello {{first_name}}",
  "tags": {"campaign": "42"},
  "recipientsS3Key": "recipients/{org}/....jsonl"
}
```
- The response is the job (`id`, `status: PENDING`). Lead Orbit stores the `id` on its campaign and polls `GET /jobs/{id}` for progress (`linesRead`, `queued`, `total`, counts per status).
- Give `recipients: [{email, vars}]` (up to 1000) instead of `recipientsS3Key` for small sends. The service writes them to S3 itself, so they take the same path.
- File format: one `{"email": "...", "vars": {...}}` per line. Bad lines are skipped.
- Marketing mail gets one-click `List-Unsubscribe` headers (required by Gmail and Yahoo). The token is HMAC-signed with `MAIL_UNSUBSCRIBE_SECRET`, and the Lead Orbit API must verify it.

## Message formats (contract)

| Where | Body |
|---|---|
| SQS `leadorbit-email-campaign-jobs` | `{"jobId", "organizationId", "stream": "MARKETING", "bucket", "key", "startLine": 0, "produced": 0, "chunk": 0}` |
| Kafka `mail.send` / `mail.send.transactional` (key `jobId:seq`) | `{"jobId", "organizationId", "seq": 17, "email": "a@b.com", "vars": {"first_name": "Asha"}}` |
| Kafka `mail.job-events` (key `jobId`) | `{"type": "SPLIT_PROGRESS" \| "SPLIT_DONE" \| "SPLIT_FAILED", "jobId", "nextLine", "total", "error"}` |

`seq` is the line number in the file, so a line keeps the same identity however often it is produced.

## Run locally

```
docker compose -f docker-compose.dev.yml up -d      # Kafka, Redis (6380), LocalStack S3+SQS
export MAIL_INTERNAL_TOKEN=dev-token REDIS_URL=redis://127.0.0.1:6380/3 \
       AWS_ENDPOINT_OVERRIDE=http://127.0.0.1:4566 AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test \
       MAIL_SQS_RETRY_URL=http://127.0.0.1:4566/000000000000/leadorbit-email-send-retries \
       MAIL_DB_URL='jdbc:mariadb://127.0.0.1:3306/leadorbit_mail_dev?createDatabaseIfNotExist=true&useBulkStmts=true'
mvn -pl service -am spring-boot:run                 # API on :8020, SES simulated
mvn test                                            # all three parts; needs the local MariaDB (creates leadorbit_mail_it)
```
SES stays **simulated** unless `MAIL_SES_MODE=live`.
- Domains verify at once and sends return fake ids.
- An address containing `+reject` is refused, so failure paths can be tried.

There is no Lambda locally. With `MAIL_SQS_JOBS_URL` blank, the service reads the file itself with the same contract code and sends the same Kafka records and events, so everything after the Lambda behaves the same.

## Deploy to AWS

Everything is in [infrastructure/terraform/](infrastructure/terraform/):

```
                    ┌──────────────── VPC 10.40.0.0/16 (3 zones) ─────────────────┐
 Lead Orbit EC2 ──peering──► internal ALB :80 ──► ECS Fargate: email service (2-8 tasks)
 (its own VPC)      │                                   │   │   │   │
                    │        MSK Kafka (3 brokers, IAM) ◄┘   │   │   └► RDS MariaDB (Multi-AZ, TLS)
                    │              ▲                         │   └────► ElastiCache Valkey (TLS, auth)
                    │   Lambda splitter ◄── SQS campaign-jobs ◄──┘ (producer)
                    │        │                               SQS retry ◄──► service
                    │        └──► S3 recipients bucket (gateway endpoint, expires after 30 days)
                    │   NAT ──► SES, SQS, Secrets Manager, ECR, CloudWatch
                    └──────────────────────────────────────────────────────────────┘
 Secrets Manager: internal token, unsubscribe secret, DB password, Redis URL (generated)
 CloudWatch alarms ──► SNS ──► email: DLQ not empty, jobs waiting, Lambda errors, no healthy
                                       service, DB storage, SES bounce and complaint rates
```

| File | Creates |
|---|---|
| `network.tf` | VPC, public/private subnets in 3 zones, NAT, S3 gateway endpoint, optional peering to the Lead Orbit VPC |
| `security_groups.tf` | Who may talk to whom (only the Lead Orbit VPC can reach the API) |
| `storage.tf` | Recipients bucket: private, encrypted, TLS only, files expire after `recipients_retention_days` |
| `queues.tf` | Standard SQS queues `campaign-jobs` and `send-retries`, one shared `dead-letters` queue, all tagged with Name and Purpose |
| `kafka.tf` | MSK cluster with IAM sign-in, TLS, replication 3 / min in-sync 2 |
| `data.tf` | ElastiCache Valkey (rate limits) and RDS MariaDB 11.4 (`leadorbit_mail`) |
| `secrets.tf` | Generated secrets in Secrets Manager |
| `iam.tf` | Least-privilege roles for the service task, its execution and the Lambda |
| `service.tf` | ECR, ECS cluster, task definition, service, internal ALB, CPU autoscaling |
| `lambda.tf` | The splitter Lambda and its SQS trigger |
| `ses.tf` | Optional: VDM, managed dedicated IP pool, SES events → SNS → SQS (analytics phase) |
| `monitoring.tf` | Alarms |

### First deploy

The AWS keys go in your shell only, never in a file:
```
export AWS_ACCESS_KEY_ID=...  AWS_SECRET_ACCESS_KEY=...  AWS_REGION=ap-southeast-2
```

1. Build the Lambda jar: `mvn package`.
2. Prepare Terraform:
   - `cd infrastructure/terraform && cp terraform.tfvars.example terraform.tfvars`, then set the Lead Orbit VPC id, CIDR and route table.
   - Optional: set up remote state with `backend.tf.example`.
3. Create the repository first: `terraform init && terraform apply -target=aws_ecr_repository.service`.
4. Build and push the service image:
   ```
   aws ecr get-login-password | docker login --username AWS --password-stdin <ecr_repository_url host>
   docker buildx build --platform linux/arm64 -t <ecr_repository_url>:<tag> --push .
   ```
5. Set `service_image_tag = "<tag>"` in `terraform.tfvars`, then `terraform apply`. The first run takes about 30-40 minutes; MSK is the slow part.
6. Connect Lead Orbit:
   - Put the `email_service_url` output in the Lead Orbit `.env.production` (as `EMAIL_SERVICE_URL`).
   - Copy `internal_token` from the `service_secret_arn` secret into the same file, and `unsubscribe_secret` too. Use the console or `aws secretsmanager get-secret-value`; never paste them in chat.

**Later deploys:**
- Service: push a new image tag, set `service_image_tag`, `terraform apply`. ECS rolls tasks over and rolls back on failure.
- Lambda: `mvn package`, then `terraform apply` (it notices the new jar).

### Rough monthly cost (ap-southeast-2 Sydney, defaults, before SES; rough)
| Piece | About |
|---|---|
| MSK, 3 × kafka.t3.small + 300 GB | $130 |
| RDS db.t4g.small Multi-AZ + 50 GB | $65 |
| ECS Fargate, 2 × (1 vCPU, 2 GB ARM) | $60 |
| NAT gateway (one) + traffic | $40 |
| ElastiCache, 2 × cache.t4g.micro | $25 |
| Internal ALB | $20 |
| Lambda, SQS, S3, Secrets Manager, CloudWatch | under $15 |
| **Total** | **about $350** |

SES is on top: $0.10 per 1,000 emails, so a 1M campaign is $100. VDM and dedicated IPs are extra and off by default.

## Production checklist
- **SES (manual, not Terraform):** request production access and a higher sending rate in the region from the SES console.
- **IAM:** created by Terraform with least privilege. The deploying user needs admin-level rights for the first `apply` (VPC, IAM, MSK, RDS...).
- **VDM:** marketing configuration sets ask for VDM engagement metrics and Guardian. Turn on `enable_ses_vdm`, or check that SES accepts those options with VDM off on the account.
- **Reputation policy ARNs:** check `MAIL_REPUTATION_POLICY_*` against the SES console. The defaults follow the documented naming but have not been checked against a live account.
- **Kafka:** 3 brokers with `MAIL_KAFKA_REPLICATION=3`. `mail.send` has 48 partitions, so up to 48 sender consumers across instances.
- **Throughput:** limited by the SES account rate, not by this service. At 500 emails per second, 1,000,000 emails take about 35 minutes.
- **Separate database:** `leadorbit_mail`, separate from the Lead Orbit app database.
