package si.leadorbit.mail.send;

import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.ThreadLocalRandom;
import java.util.concurrent.TimeUnit;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.context.SmartLifecycle;
import org.springframework.stereotype.Component;
import org.springframework.util.StringUtils;

import si.leadorbit.mail.config.MailProperties;
import si.leadorbit.mail.contract.SendRecord;
import software.amazon.awssdk.services.sqs.SqsClient;
import software.amazon.awssdk.services.sqs.model.DeleteMessageBatchRequestEntry;
import software.amazon.awssdk.services.sqs.model.Message;

/**
 * Delayed retries. Kafka cannot hold a record back for a while, SQS can (DelaySeconds, up to 15 minutes), so a
 * throttled or failed send goes to SQS with exponential backoff and comes back onto its Kafka topic when due.
 * The SQS queue should have its own redrive policy to an SQS dead-letter queue for messages that cannot be read.
 *
 * <p>Without {@code mail.sqs.retry-queue-url} (local development) retries wait in memory instead. A retry lost
 * either way (restart, SQS trouble) is not lost for good: {@link JobMaintenance} re-queues rows that stayed
 * RETRYING longer than the longest backoff.
 */
@Component
public class RetryQueue implements SmartLifecycle {

    private static final Logger log = LoggerFactory.getLogger(RetryQueue.class);

    private final SqsClient sqs;
    private final SendTopics topics;
    private final MailProperties props;
    private final ScheduledExecutorService local = Executors.newSingleThreadScheduledExecutor(
            Thread.ofVirtual().name("retry-local").factory());
    private volatile boolean running;
    private final List<Thread> pollers = new ArrayList<>();

    public RetryQueue(SqsClient sqs, SendTopics topics, MailProperties props) {
        this.sqs = sqs;
        this.topics = topics;
        this.props = props;
    }

    private boolean useSqs() {
        return StringUtils.hasText(props.sqs().retryQueueUrl());
    }

    /** Backoff for the given attempt (1-based): 30s, 60s, 120s, 240s, 480s, then 900s, each with +-20% jitter. */
    static int delaySeconds(int attempt) {
        long base = Math.min(900, 30L << Math.max(0, Math.min(attempt - 1, 5)));
        double jitter = 0.8 + ThreadLocalRandom.current().nextDouble() * 0.4;
        return (int) Math.min(900, Math.max(1, Math.round(base * jitter)));
    }

    /** The row already exists, so the record carries no address: the sender claims the RETRYING row by seq. */
    public void schedule(JobRecord.Stream stream, String jobId, String organizationId, int seq, int attempt) {
        int delay = delaySeconds(attempt);
        String body = stream.name() + "|" + jobId + "|" + organizationId + "|" + seq;
        if (useSqs()) {
            sqs.sendMessage(b -> b.queueUrl(props.sqs().retryQueueUrl()).messageBody(body).delaySeconds(delay));
        } else {
            local.schedule(() -> topics.publish(stream, List.of(new SendRecord(jobId, organizationId, seq, null, null))),
                    delay, TimeUnit.SECONDS);
        }
    }

    private void poll() {
        String url = props.sqs().retryQueueUrl();
        while (running) {
            try {
                List<Message> msgs = sqs.receiveMessage(b -> b.queueUrl(url).maxNumberOfMessages(10)
                        .waitTimeSeconds(20).visibilityTimeout(60)).messages();
                if (msgs.isEmpty()) {
                    continue;
                }
                var done = new ArrayList<DeleteMessageBatchRequestEntry>();
                for (Message m : msgs) {
                    String[] p = m.body().split("\\|");
                    try {
                        topics.publish(JobRecord.Stream.valueOf(p[0]),
                                List.of(new SendRecord(p[1], p[2], Integer.parseInt(p[3]), null, null)));
                        done.add(DeleteMessageBatchRequestEntry.builder().id(m.messageId())
                                .receiptHandle(m.receiptHandle()).build());
                    } catch (RuntimeException e) {
                        // Not deleted: SQS shows it again after the visibility timeout, then its redrive policy.
                        log.warn("Retry {} not re-queued: {}", m.body(), e.getMessage());
                    }
                }
                if (!done.isEmpty()) {
                    sqs.deleteMessageBatch(b -> b.queueUrl(url).entries(done));
                }
            } catch (RuntimeException e) {
                if (running) {
                    log.warn("SQS retry poll failed: {}", e.getMessage());
                    sleep(5000);
                }
            }
        }
    }

    private static void sleep(long ms) {
        try {
            Thread.sleep(ms);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }

    @Override
    public void start() {
        running = true;
        if (useSqs()) {
            for (int i = 0; i < props.sqs().pollers(); i++) {
                pollers.add(Thread.ofVirtual().name("retry-poller-" + i).start(this::poll));
            }
        } else {
            log.warn("mail.sqs.retry-queue-url is not set: retries wait in memory (development only)");
        }
    }

    @Override
    public void stop() {
        running = false;
        pollers.forEach(Thread::interrupt);
        local.shutdownNow();
    }

    @Override
    public boolean isRunning() {
        return running;
    }
}
