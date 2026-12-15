package si.leadorbit.mail.config;

import java.time.Duration;
import java.util.List;

import org.springframework.boot.context.properties.ConfigurationProperties;

/**
 * All settings under {@code mail.*}. Defaults are safe for local development: SES runs in simulation mode,
 * so nothing is ever sent until {@code mail.ses.mode=live} is set on purpose.
 */
@ConfigurationProperties(prefix = "mail")
public record MailProperties(
        String internalToken,
        Aws aws,
        Ses ses,
        Kafka kafka,
        S3 s3,
        Sqs sqs,
        Sending sending,
        Events events) {

    public record Aws(String region, String accountId, String endpointOverride) {
    }

    /**
     * @param mode                    simulation (default, nothing leaves the machine) or live
     * @param tenantPrefix            SES tenant names are {prefix}-{organizationId}
     * @param reputationPolicyNone    ARN of the SES-managed "none" reputation policy
     * @param reputationPolicyStandard ARN of the SES-managed "standard" reputation policy
     * @param reputationPolicyStrict  ARN of the SES-managed "strict" reputation policy
     * @param mailFromSubdomain       custom MAIL FROM is {mailFromSubdomain}.{domain}
     * @param dedicatedPoolMarketing  dedicated IP pool for marketing mail (blank: shared pool)
     * @param dedicatedPoolTransactional dedicated IP pool for transactional mail (blank: shared pool)
     */
    public record Ses(
            String mode,
            String tenantPrefix,
            String reputationPolicyNone,
            String reputationPolicyStandard,
            String reputationPolicyStrict,
            String mailFromSubdomain,
            String dedicatedPoolMarketing,
            String dedicatedPoolTransactional,
            String archiveArn) {

        public boolean live() {
            return "live".equalsIgnoreCase(mode);
        }
    }

    /**
     * Topic names are fixed in {@link si.leadorbit.mail.contract.Topics} (the Lambda uses the same ones). Bulk
     * and transactional mail have separate topics and consumers, so a receipt or login code never waits behind a
     * million-recipient campaign.
     */
    public record Kafka(int sendPartitions, int sendConcurrency, int transactionalConcurrency,
                        short replicationFactor) {
    }

    public record S3(String bucket, String recipientsPrefix) {
    }

    /**
     * @param jobsQueueUrl  SQS queue (campaign-jobs) that triggers the splitter Lambda. Blank (development only): the
     *                      service reads the file itself, the same way the Lambda would.
     * @param retryQueueUrl SQS queue for delayed retries of single emails
     */
    public record Sqs(String jobsQueueUrl, String retryQueueUrl, int pollers, int maxAttempts) {
    }

    /**
     * @param splitBatch            recipients written to the database and Kafka per batch
     * @param defaultTenantRate     emails per second for a tenant without its own limit
     * @param accountRateFallback   emails per second when the SES account quota cannot be read
     * @param accountRateHeadroom   fraction of the SES account rate we use (leave room for other senders)
     * @param sendThreads           virtual threads sending in parallel per consumer batch
     * @param unsubscribeBaseUrl    one-click unsubscribe endpoint in the Lead Orbit API
     * @param unsubscribeSecret     HMAC key for unsubscribe links (shared with the Lead Orbit API)
     */
    public record Sending(int splitBatch, double defaultTenantRate, double accountRateFallback,
                          double accountRateHeadroom, int sendThreads, Duration jobCacheTtl,
                          String unsubscribeBaseUrl, String unsubscribeSecret) {
    }

    /**
     * SES event publishing. Leave the topic blank until analytics (SNS -> SQS) is built; configuration sets
     * created before that can be backfilled with POST /v1/tenants/{id}/configuration-sets/{name}/events.
     */
    public record Events(String snsTopicArn, List<String> types) {
    }
}
