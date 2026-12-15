package si.leadorbit.mail.send;

import java.time.Instant;
import java.util.Map;

public record JobRecord(
        String id,
        String organizationId,
        String idempotencyKey,
        String externalRef,
        Stream stream,
        String configurationSet,
        String fromAddress,
        String fromName,
        String replyTo,
        String subject,
        String html,
        String textBody,
        Map<String, String> tags,
        String recipientsS3Key,
        Status status,
        int total,
        long splitOffset,
        long splitProduced,
        String error,
        Instant createdAt,
        Instant finishedAt) {

    public enum Stream {
        MARKETING, TRANSACTIONAL
    }

    /**
     * PENDING: accepted, waiting for the splitter. SPLITTING: recipients being read from S3. SENDING: all
     * recipients queued. PAUSED: stopped by the team or by SES; resume re-queues what is left. COMPLETED: every
     * email settled. CANCELLED: what was left was skipped. FAILED: could not be started (e.g. unreadable file).
     */
    public enum Status {
        PENDING, SPLITTING, SENDING, PAUSED, COMPLETED, CANCELLED, FAILED;

        public boolean active() {
            return this == PENDING || this == SPLITTING || this == SENDING;
        }
    }
}
