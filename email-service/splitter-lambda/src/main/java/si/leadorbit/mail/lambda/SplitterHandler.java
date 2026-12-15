package si.leadorbit.mail.lambda;

import java.util.ArrayList;
import java.util.Map;
import java.util.Properties;

import org.apache.kafka.clients.producer.KafkaProducer;
import org.apache.kafka.clients.producer.ProducerConfig;
import org.apache.kafka.common.serialization.StringSerializer;

import com.amazonaws.services.lambda.runtime.Context;
import com.amazonaws.services.lambda.runtime.RequestHandler;
import com.amazonaws.services.lambda.runtime.events.SQSBatchResponse;
import com.amazonaws.services.lambda.runtime.events.SQSEvent;

import si.leadorbit.mail.contract.Json;
import si.leadorbit.mail.contract.SplitRequest;
import software.amazon.awssdk.http.urlconnection.UrlConnectionHttpClient;
import software.amazon.awssdk.services.s3.S3Client;
import software.amazon.awssdk.services.s3.model.NoSuchKeyException;
import software.amazon.awssdk.services.sqs.SqsClient;
import software.amazon.awssdk.services.sqs.model.MessageAttributeValue;

/**
 * Lambda entry point, triggered by the standard SQS queue {@code leadorbit-email-campaign-jobs} (batch size 1,
 * partial batch responses on). A standard queue can deliver an event twice: the second reader only produces
 * records the senders already have, and they are skipped. Environment:
 * <ul>
 *   <li>KAFKA_BOOTSTRAP: broker list (MSK: the IAM bootstrap string, port 9098)</li>
 *   <li>KAFKA_SECURITY: PLAINTEXT (default) or MSK_IAM</li>
 *   <li>JOBS_QUEUE_URL: the same campaign-jobs queue, for continuations</li>
 *   <li>BATCH_SIZE: records per Kafka flush (default 2000)</li>
 *   <li>SAFETY_SECONDS: hand over to a continuation when less than this is left (default 90)</li>
 * </ul>
 * Clients are created once per Lambda container and reused across invocations.
 */
public class SplitterHandler implements RequestHandler<SQSEvent, SQSBatchResponse> {

    private static final S3Client S3 = S3Client.builder().httpClientBuilder(UrlConnectionHttpClient.builder()).build();
    private static final SqsClient SQS = SqsClient.builder().httpClientBuilder(UrlConnectionHttpClient.builder()).build();
    private static final KafkaProducer<String, String> KAFKA = new KafkaProducer<>(kafkaProps());
    private static final String QUEUE = System.getenv("JOBS_QUEUE_URL");
    private static final int BATCH = intEnv("BATCH_SIZE", 2000);
    private static final long SAFETY_MS = intEnv("SAFETY_SECONDS", 90) * 1000L;

    private final Splitter splitter = new Splitter(
            req -> S3.getObject(b -> b.bucket(req.bucket()).key(req.key())),
            KAFKA,
            SplitterHandler::queueContinuation,
            BATCH);

    static Properties kafkaProps() {
        var p = new Properties();
        p.put(ProducerConfig.BOOTSTRAP_SERVERS_CONFIG, System.getenv().getOrDefault("KAFKA_BOOTSTRAP", "localhost:9092"));
        p.put(ProducerConfig.KEY_SERIALIZER_CLASS_CONFIG, StringSerializer.class.getName());
        p.put(ProducerConfig.VALUE_SERIALIZER_CLASS_CONFIG, StringSerializer.class.getName());
        p.put(ProducerConfig.ACKS_CONFIG, "all");
        p.put(ProducerConfig.ENABLE_IDEMPOTENCE_CONFIG, "true");
        p.put(ProducerConfig.COMPRESSION_TYPE_CONFIG, "zstd");
        p.put(ProducerConfig.LINGER_MS_CONFIG, "20");
        p.put(ProducerConfig.BATCH_SIZE_CONFIG, "262144");
        if ("MSK_IAM".equals(System.getenv("KAFKA_SECURITY"))) {
            p.put("security.protocol", "SASL_SSL");
            p.put("sasl.mechanism", "AWS_MSK_IAM");
            p.put("sasl.jaas.config", "software.amazon.msk.auth.iam.IAMLoginModule required;");
            p.put("sasl.client.callback.handler.class", "software.amazon.msk.auth.iam.IAMClientCallbackHandler");
        }
        return p;
    }

    private static int intEnv(String name, int dflt) {
        String v = System.getenv(name);
        return v == null || v.isBlank() ? dflt : Integer.parseInt(v.trim());
    }

    /** Next piece of the same file, back onto the campaign-jobs queue (attributes name it in the console). */
    static void queueContinuation(SplitRequest next) {
        SQS.sendMessage(b -> b.queueUrl(QUEUE).messageBody(Json.write(next)).messageAttributes(Map.of(
                "jobId", attr(next.jobId()),
                "organizationId", attr(next.organizationId()),
                "startLine", attr(String.valueOf(next.startLine())))));
    }

    private static MessageAttributeValue attr(String value) {
        return MessageAttributeValue.builder().dataType("String").stringValue(value).build();
    }

    @Override
    public SQSBatchResponse handleRequest(SQSEvent event, Context ctx) {
        var failures = new ArrayList<SQSBatchResponse.BatchItemFailure>();
        for (var msg : event.getRecords()) {
            SplitRequest req;
            try {
                req = Json.read(msg.getBody(), SplitRequest.class);
            } catch (IllegalArgumentException e) {
                ctx.getLogger().log("Dropping unreadable message " + msg.getMessageId() + ": " + e.getMessage());
                continue;
            }
            try {
                var res = splitter.run(req, () -> ctx.getRemainingTimeInMillis() < SAFETY_MS);
                ctx.getLogger().log("job " + req.jobId() + " chunk " + req.chunk() + " " + Splitter.describe(res));
            } catch (NoSuchKeyException e) {
                splitter.fail(req, "Recipient file not found in S3");
            } catch (IllegalArgumentException e) {
                // e.g. more lines than a job can hold: retrying will not help
                splitter.fail(req, e.getMessage());
            } catch (Exception e) {
                ctx.getLogger().log("job " + req.jobId() + " chunk " + req.chunk() + " failed, SQS will retry: " + e);
                failures.add(new SQSBatchResponse.BatchItemFailure(msg.getMessageId()));
            }
        }
        return new SQSBatchResponse(failures);
    }
}
