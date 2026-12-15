package si.leadorbit.mail.send;

import java.util.Map;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.stereotype.Component;
import org.springframework.util.StringUtils;

import si.leadorbit.mail.config.MailProperties;
import si.leadorbit.mail.contract.JobEvent;
import si.leadorbit.mail.contract.Json;
import si.leadorbit.mail.contract.RecipientFile;
import si.leadorbit.mail.contract.SplitRequest;
import si.leadorbit.mail.contract.Topics;
import software.amazon.awssdk.services.s3.S3Client;
import software.amazon.awssdk.services.s3.model.NoSuchKeyException;
import software.amazon.awssdk.services.sqs.SqsClient;
import software.amazon.awssdk.services.sqs.model.MessageAttributeValue;

/**
 * The producer side: puts a job's {@link SplitRequest} on the standard SQS queue {@code campaign-jobs}, which
 * triggers the splitter Lambda. A standard queue may deliver a message twice; a second reader of the same file
 * only produces records the senders already have, and those are skipped (each (job, line) is sent once).
 * The message carries attributes (job id, organization) so it can be identified in the console or the
 * dead-letter queue without decoding the body.
 *
 * <p>Without {@code mail.sqs.jobs-queue-url} (development only) the service plays the Lambda itself, with the
 * same file reader and the same Kafka records and events, so the rest of the flow is identical.
 */
@Component
public class JobDispatcher {

    private static final Logger log = LoggerFactory.getLogger(JobDispatcher.class);

    private final SqsClient sqs;
    private final S3Client s3;
    private final KafkaTemplate<String, String> kafka;
    private final MailProperties props;

    public JobDispatcher(SqsClient sqs, S3Client s3, KafkaTemplate<String, String> kafka, MailProperties props) {
        this.sqs = sqs;
        this.s3 = s3;
        this.kafka = kafka;
        this.props = props;
    }

    static MessageAttributeValue attr(String value) {
        return MessageAttributeValue.builder().dataType("String").stringValue(value).build();
    }

    public SplitRequest request(JobRecord job) {
        return new SplitRequest(job.id(), job.organizationId(), job.stream().name(), props.s3().bucket(),
                job.recipientsS3Key(), job.splitOffset(), job.splitProduced(), 0);
    }

    public void dispatch(JobRecord job) {
        var req = request(job);
        String url = props.sqs().jobsQueueUrl();
        if (StringUtils.hasText(url)) {
            sqs.sendMessage(b -> b.queueUrl(url).messageBody(Json.write(req)).messageAttributes(Map.of(
                    "jobId", attr(job.id()),
                    "organizationId", attr(job.organizationId()),
                    "startLine", attr(String.valueOf(req.startLine())))));
        } else {
            Thread.ofVirtual().name("local-split-" + job.id()).start(() -> splitLocally(req));
        }
    }

    /** Development stand-in for the Lambda (no time limit, so no continuations). */
    void splitLocally(SplitRequest req) {
        String topic = Topics.send(req.stream());
        long[] produced = {req.produced()};
        try (var in = s3.getObject(b -> b.bucket(req.bucket()).key(req.key()))) {
            var res = RecipientFile.split(in, req.jobId(), req.organizationId(), req.startLine(),
                    props.sending().splitBatch(), (batch, nextLine) -> {
                        var futures = batch.stream().map(r -> kafka.send(topic, r.key(), Json.write(r))).toList();
                        futures.forEach(f -> f.join());
                        produced[0] += batch.size();
                        event(JobEvent.progress(req.jobId(), nextLine, produced[0]));
                    }, () -> false);
            event(JobEvent.done(req.jobId(), res.nextLine(), produced[0]));
        } catch (NoSuchKeyException e) {
            event(JobEvent.failed(req.jobId(), "Recipient file not found in S3"));
        } catch (Exception e) {
            log.warn("Local split of {} stopped: {} (maintenance will restart it)", req.jobId(), e.toString());
        }
    }

    private void event(JobEvent e) {
        kafka.send(Topics.JOB_EVENTS, e.jobId(), Json.write(e)).join();
    }
}
