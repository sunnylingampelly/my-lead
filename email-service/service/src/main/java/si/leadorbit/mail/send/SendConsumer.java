package si.leadorbit.mail.send;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.Semaphore;

import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.kafka.support.Acknowledgment;
import org.springframework.stereotype.Component;

import jakarta.annotation.PreDestroy;
import si.leadorbit.mail.config.MailProperties;
import si.leadorbit.mail.contract.Json;
import si.leadorbit.mail.contract.SendRecord;
import si.leadorbit.mail.contract.Topics;
import si.leadorbit.mail.tenant.TenantRecord;

/**
 * The senders. Each poll brings up to 500 records; they are grouped by job, claimed in the database in one
 * statement per job, then sent in parallel on virtual threads, each waiting for its rate-limit token. Results
 * are written back in one batch and only then is the Kafka batch acknowledged.
 *
 * <p>A record is never the source of truth: if the job is paused, cancelled or the row is already settled, the
 * record is simply dropped. Pause leaves rows QUEUED, and resume re-publishes them.
 */
@Component
public class SendConsumer {

    private static final Logger log = LoggerFactory.getLogger(SendConsumer.class);

    private final SendContext context;
    private final MessageRepository messages;
    private final JobRepository jobs;
    private final MessageSender sender;
    private final RateLimiter limiter;
    private final AccountQuota quota;
    private final RetryQueue retries;
    private final MailProperties props;
    private final ExecutorService pool = Executors.newVirtualThreadPerTaskExecutor();
    private final Semaphore inFlight;

    public SendConsumer(SendContext context, MessageRepository messages, JobRepository jobs, MessageSender sender,
                        RateLimiter limiter, AccountQuota quota, RetryQueue retries, MailProperties props) {
        this.context = context;
        this.messages = messages;
        this.jobs = jobs;
        this.sender = sender;
        this.limiter = limiter;
        this.quota = quota;
        this.retries = retries;
        this.props = props;
        this.inFlight = new Semaphore(props.sending().sendThreads());
    }

    @KafkaListener(topics = Topics.SEND, containerFactory = "sendListenerFactory", groupId = "mail-senders")
    public void onBulk(List<ConsumerRecord<String, String>> records, Acknowledgment ack) throws InterruptedException {
        process(records);
        ack.acknowledge();
    }

    @KafkaListener(topics = Topics.SEND_TRANSACTIONAL, containerFactory = "transactionalListenerFactory",
            groupId = "mail-senders-transactional")
    public void onTransactional(List<ConsumerRecord<String, String>> records, Acknowledgment ack)
            throws InterruptedException {
        process(records);
        ack.acknowledge();
    }

    public void process(List<ConsumerRecord<String, String>> records) throws InterruptedException {
        Map<String, List<SendRecord>> byJob = new LinkedHashMap<>();
        for (var r : records) {
            try {
                var rec = Json.read(r.value(), SendRecord.class);
                byJob.computeIfAbsent(rec.jobId(), k -> new ArrayList<>()).add(rec);
            } catch (RuntimeException e) {
                log.warn("Dropping unreadable send record {}: {}", r.key(), e.getMessage());
            }
        }
        for (var e : byJob.entrySet()) {
            processJob(e.getKey(), e.getValue());
        }
    }

    private void processJob(String jobId, List<SendRecord> recs) throws InterruptedException {
        var job = context.job(jobId).orElse(null);
        if (job == null) {
            return;
        }
        // A record can only act on its own organization's job (the Lambda copies the id from the SQS event).
        recs = recs.stream().filter(r -> job.organizationId().equals(r.organizationId())).toList();
        switch (job.status()) {
            case PAUSED -> {
                messages.park(jobId, job.organizationId(), recs, "QUEUED");
                return;
            }
            case CANCELLED -> {
                messages.park(jobId, job.organizationId(), recs, "SKIPPED");
                return;
            }
            case COMPLETED, FAILED -> {
                return;
            }
            default -> {
            }
        }
        TenantRecord tenant = context.tenant(job.organizationId()).orElse(null);
        if (tenant == null) {
            return;
        }
        if (!tenant.sendingEnabled() || !quota.sendingEnabled()) {
            messages.park(jobId, job.organizationId(), recs, "QUEUED");
            pauseJob(job, !tenant.sendingEnabled() ? "Sending is paused for this organization"
                    : "SES has paused sending for the account");
            return;
        }

        var claimed = messages.claim(jobId, job.organizationId(), recs);
        if (claimed.isEmpty()) {
            return;
        }
        double tenantRate = tenant.maxSendRate() != null ? tenant.maxSendRate() : props.sending().defaultTenantRate();

        var futures = new ArrayList<Future<MessageSender.Outcome>>(claimed.size());
        for (var m : claimed) {
            futures.add(pool.submit(() -> {
                inFlight.acquire();
                try {
                    limiter.acquire(job.organizationId(), tenantRate);
                    return sender.send(tenant, job, m);
                } catch (InterruptedException ie) {
                    Thread.currentThread().interrupt();
                    return new MessageSender.Outcome(MessageSender.Result.PAUSED, null, "Shutting down");
                } catch (RuntimeException ex) {
                    // Rate limiter (Redis) trouble: nothing reached SES, so retrying is safe.
                    return new MessageSender.Outcome(MessageSender.Result.RETRY, null, "Before send: " + ex.getMessage());
                } finally {
                    inFlight.release();
                }
            }));
        }

        var settled = new ArrayList<MessageRepository.Outcome>(claimed.size());
        var toRetry = new ArrayList<MessageRepository.Claimed>();
        String pausedBy = null;
        for (int i = 0; i < claimed.size(); i++) {
            var m = claimed.get(i);
            MessageSender.Outcome o;
            try {
                o = futures.get(i).get();
            } catch (java.util.concurrent.ExecutionException ex) {
                o = new MessageSender.Outcome(MessageSender.Result.RETRY, null, String.valueOf(ex.getCause()));
            }
            switch (o.result()) {
                case SENT -> settled.add(new MessageRepository.Outcome(jobId, m.seq(), "SENT", o.sesMessageId(), null));
                case FAILED -> settled.add(new MessageRepository.Outcome(jobId, m.seq(), "FAILED", null, o.error()));
                case RETRY -> {
                    if (m.attempts() >= props.sqs().maxAttempts()) {
                        settled.add(new MessageRepository.Outcome(jobId, m.seq(), "FAILED", null,
                                "Gave up after " + m.attempts() + " attempts: " + o.error()));
                    } else {
                        settled.add(new MessageRepository.Outcome(jobId, m.seq(), "RETRYING", null, o.error()));
                        toRetry.add(m);
                    }
                }
                case PAUSED -> {
                    settled.add(new MessageRepository.Outcome(jobId, m.seq(), "QUEUED", null, o.error()));
                    pausedBy = o.error();
                }
            }
        }
        // Settle first: a retry that came back before its row said RETRYING could not be claimed and would be lost.
        messages.settle(settled);
        for (var m : toRetry) {
            retries.schedule(job.stream(), jobId, job.organizationId(), m.seq(), m.attempts());
        }
        if (pausedBy != null && !pausedBy.equals("Shutting down")) {
            pauseJob(job, pausedBy);
        }
    }

    private void pauseJob(JobRecord job, String reason) {
        if (jobs.transition(job.id(), List.of(JobRecord.Status.PENDING, JobRecord.Status.SPLITTING, JobRecord.Status.SENDING),
                JobRecord.Status.PAUSED, reason)) {
            log.warn("Job {} paused: {}", job.id(), reason);
        }
        context.forgetJob(job.id());
    }

    @PreDestroy
    void shutdown() {
        pool.shutdown();
    }
}
