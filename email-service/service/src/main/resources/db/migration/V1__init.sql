-- Lead Orbit email service: its own database (leadorbit_mail), never the Lead Orbit app database.
-- organization_id is the Lead Orbit organization's UUID; the service trusts it because only the Lead Orbit API
-- (holding the internal token) can call it.

CREATE TABLE mail_tenant (
    organization_id   VARCHAR(36)  NOT NULL PRIMARY KEY,
    ses_tenant_name   VARCHAR(64)  NOT NULL,
    ses_tenant_arn    VARCHAR(255) NULL,
    reputation_policy VARCHAR(16)  NOT NULL DEFAULT 'standard',
    suppression_scope VARCHAR(16)  NOT NULL DEFAULT 'TENANT',
    sending_status    VARCHAR(16)  NOT NULL DEFAULT 'ENABLED',
    max_send_rate     DOUBLE       NULL,
    created_at        DATETIME(6)  NOT NULL,
    updated_at        DATETIME(6)  NOT NULL,
    CONSTRAINT uq_mail_tenant_ses_tenant_name UNIQUE (ses_tenant_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- An SES identity belongs to the whole AWS account, so one domain can belong to only one organization.
CREATE TABLE mail_domain (
    id                        VARCHAR(36)  NOT NULL PRIMARY KEY,
    organization_id           VARCHAR(36)  NOT NULL,
    domain                    VARCHAR(253) NOT NULL,
    identity_arn              VARCHAR(512) NOT NULL,
    dkim_mode                 VARCHAR(16)  NOT NULL,
    dkim_selector             VARCHAR(63)  NULL,
    dkim_public_key           TEXT         NULL,
    dkim_tokens               TEXT         NULL,
    dkim_status               VARCHAR(24)  NOT NULL DEFAULT 'PENDING',
    verified                  BOOLEAN      NOT NULL DEFAULT FALSE,
    mail_from_domain          VARCHAR(253) NULL,
    mail_from_status          VARCHAR(24)  NULL,
    default_configuration_set VARCHAR(64)  NULL,
    last_checked_at           DATETIME(6)  NULL,
    created_at                DATETIME(6)  NOT NULL,
    CONSTRAINT uq_mail_domain_domain UNIQUE (domain),
    CONSTRAINT fk_mail_domain_tenant FOREIGN KEY (organization_id)
        REFERENCES mail_tenant (organization_id) ON DELETE CASCADE,
    INDEX ix_mail_domain_organization_id (organization_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE mail_configuration_set (
    id              VARCHAR(36)  NOT NULL PRIMARY KEY,
    organization_id VARCHAR(36)  NOT NULL,
    name            VARCHAR(40)  NOT NULL,
    purpose         VARCHAR(16)  NOT NULL,
    ses_name        VARCHAR(64)  NOT NULL,
    arn             VARCHAR(512) NOT NULL,
    settings        TEXT         NOT NULL,
    events_enabled  BOOLEAN      NOT NULL DEFAULT FALSE,
    created_at      DATETIME(6)  NOT NULL,
    updated_at      DATETIME(6)  NOT NULL,
    CONSTRAINT uq_mail_configuration_set_ses_name UNIQUE (ses_name),
    CONSTRAINT uq_mail_configuration_set_organization_id_name UNIQUE (organization_id, name),
    CONSTRAINT fk_mail_configuration_set_tenant FOREIGN KEY (organization_id)
        REFERENCES mail_tenant (organization_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE mail_job (
    id                 VARCHAR(36)  NOT NULL PRIMARY KEY,
    organization_id    VARCHAR(36)  NOT NULL,
    idempotency_key    VARCHAR(100) NOT NULL,
    external_ref       VARCHAR(100) NULL,
    stream             VARCHAR(16)  NOT NULL,
    configuration_set  VARCHAR(64)  NOT NULL,
    from_address       VARCHAR(320) NOT NULL,
    from_name          VARCHAR(200) NULL,
    reply_to           VARCHAR(320) NULL,
    subject            VARCHAR(998) NOT NULL,
    html               MEDIUMTEXT   NULL,
    text_body          MEDIUMTEXT   NULL,
    tags               TEXT         NULL,
    recipients_s3_key  VARCHAR(1024) NOT NULL,
    status             VARCHAR(16)  NOT NULL,
    -- total: emails the Lambda put on Kafka (known when it reports SPLIT_DONE, 0 before)
    total              INT          NOT NULL DEFAULT 0,
    -- where the Lambda got to (from SPLIT_PROGRESS), so a stalled split restarts there with the right count
    split_offset       BIGINT       NOT NULL DEFAULT 0,
    split_produced     BIGINT       NOT NULL DEFAULT 0,
    error              VARCHAR(500) NULL,
    created_at         DATETIME(6)  NOT NULL,
    updated_at         DATETIME(6)  NOT NULL,
    finished_at        DATETIME(6)  NULL,
    CONSTRAINT uq_mail_job_organization_id_idempotency_key UNIQUE (organization_id, idempotency_key),
    CONSTRAINT fk_mail_job_tenant FOREIGN KEY (organization_id)
        REFERENCES mail_tenant (organization_id) ON DELETE CASCADE,
    INDEX ix_mail_job_status (status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- One row per email, created by the sender when it first sees the Kafka record (seq = line in the file).
-- Inserting the row is the claim: a record delivered twice finds the row there and is not sent again.
-- email_key is the address for the first line with it and NULL for later lines with the same address, which
-- are stored SKIPPED: every line gets a row, so a job is complete when it has `total` rows and none open.
CREATE TABLE mail_message (
    job_id          VARCHAR(36)  NOT NULL,
    seq             INT          NOT NULL,
    organization_id VARCHAR(36)  NOT NULL,
    email           VARCHAR(320) NOT NULL,
    email_key       VARCHAR(320) NULL,
    vars            TEXT         NULL,
    status          VARCHAR(12)  NOT NULL,
    attempts        TINYINT      NOT NULL DEFAULT 0,
    claim_token     VARCHAR(36)  NULL,
    ses_message_id  VARCHAR(100) NULL,
    last_error      VARCHAR(500) NULL,
    updated_at      DATETIME(6)  NOT NULL,
    PRIMARY KEY (job_id, seq),
    INDEX ix_mail_message_job_id_status (job_id, status),
    INDEX ix_mail_message_ses_message_id (ses_message_id),
    INDEX ix_mail_message_claim_token (claim_token),
    INDEX ix_mail_message_status_updated_at (status, updated_at),
    -- the same address twice in one job's recipient file is sent once
    CONSTRAINT uq_mail_message_job_id_email_key UNIQUE (job_id, email_key),
    CONSTRAINT fk_mail_message_job FOREIGN KEY (job_id) REFERENCES mail_job (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
