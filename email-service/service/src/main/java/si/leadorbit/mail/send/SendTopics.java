package si.leadorbit.mail.send;

import java.util.List;
import java.util.concurrent.CompletableFuture;

import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.stereotype.Component;

import si.leadorbit.mail.contract.Json;
import si.leadorbit.mail.contract.SendRecord;
import si.leadorbit.mail.contract.Topics;

/**
 * The service's own writes to the send topics: retries coming back from SQS and emails re-queued when a job is
 * resumed. (First-time records come from the splitter Lambda.) Same format as the Lambda's: {@link SendRecord}.
 */
@Component
public class SendTopics {

    private final KafkaTemplate<String, String> kafka;

    public SendTopics(KafkaTemplate<String, String> kafka) {
        this.kafka = kafka;
    }

    /** Publish and wait until Kafka has them all (acks=all). */
    public void publish(JobRecord.Stream stream, List<SendRecord> records) {
        String topic = Topics.send(stream.name());
        var futures = new CompletableFuture<?>[records.size()];
        for (int i = 0; i < records.size(); i++) {
            var r = records.get(i);
            futures[i] = kafka.send(topic, r.key(), Json.write(r));
        }
        CompletableFuture.allOf(futures).join();
    }
}
