package si.leadorbit.mail.config;

import org.apache.kafka.clients.admin.NewTopic;
import org.apache.kafka.common.TopicPartition;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.kafka.config.ConcurrentKafkaListenerContainerFactory;
import org.springframework.kafka.config.TopicBuilder;
import org.springframework.kafka.core.ConsumerFactory;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.kafka.listener.ContainerProperties;
import org.springframework.kafka.listener.DeadLetterPublishingRecoverer;
import org.springframework.kafka.listener.DefaultErrorHandler;
import org.springframework.util.backoff.FixedBackOff;

import si.leadorbit.mail.contract.Topics;

/**
 * Topics (names shared with the Lambda through {@link Topics}):
 * <ul>
 *   <li>{@code mail.send}: one record per marketing email, written by the splitter Lambda, keyed
 *       {@code jobId:seq} so load spreads over all partitions. Fairness between tenants comes from the
 *       per-tenant rate limit, not from partitioning.</li>
 *   <li>{@code mail.send.transactional}: the same for transactional mail, with its own consumers.</li>
 *   <li>{@code mail.job-events}: the Lambda's progress, done and failed reports for each job.</li>
 *   <li>{@code mail.send.dlt}: records that kept failing inside a consumer (bugs, bad payloads). SES failures
 *       never land here: they go to the SQS retry queue or end as FAILED.</li>
 * </ul>
 */
@Configuration
public class KafkaConfig {

    private final MailProperties props;

    public KafkaConfig(MailProperties props) {
        this.props = props;
    }

    @Bean
    public NewTopic sendTopic() {
        return TopicBuilder.name(Topics.SEND).partitions(props.kafka().sendPartitions())
                .replicas(props.kafka().replicationFactor())
                .config("retention.ms", String.valueOf(7L * 24 * 3600 * 1000))
                .build();
    }

    @Bean
    public NewTopic transactionalTopic() {
        return TopicBuilder.name(Topics.SEND_TRANSACTIONAL).partitions(12)
                .replicas(props.kafka().replicationFactor()).build();
    }

    @Bean
    public NewTopic jobEventsTopic() {
        return TopicBuilder.name(Topics.JOB_EVENTS).partitions(6)
                .replicas(props.kafka().replicationFactor()).build();
    }

    @Bean
    public NewTopic deadLetterTopic() {
        return TopicBuilder.name(Topics.DEAD_LETTER).partitions(3)
                .replicas(props.kafka().replicationFactor()).build();
    }

    /** Batch listener with manual acks: a batch is acknowledged only after every email in it is settled. */
    @Bean
    public ConcurrentKafkaListenerContainerFactory<String, String> sendListenerFactory(
            ConsumerFactory<String, String> consumerFactory, KafkaTemplate<String, String> template) {
        return batchFactory(consumerFactory, template, props.kafka().sendConcurrency());
    }

    @Bean
    public ConcurrentKafkaListenerContainerFactory<String, String> transactionalListenerFactory(
            ConsumerFactory<String, String> consumerFactory, KafkaTemplate<String, String> template) {
        return batchFactory(consumerFactory, template, props.kafka().transactionalConcurrency());
    }

    @Bean
    public ConcurrentKafkaListenerContainerFactory<String, String> eventsListenerFactory(
            ConsumerFactory<String, String> consumerFactory, KafkaTemplate<String, String> template) {
        var f = new ConcurrentKafkaListenerContainerFactory<String, String>();
        f.setConsumerFactory(consumerFactory);
        f.setConcurrency(2);
        f.getContainerProperties().setAckMode(ContainerProperties.AckMode.RECORD);
        f.setCommonErrorHandler(deadLetterHandler(template));
        return f;
    }

    private ConcurrentKafkaListenerContainerFactory<String, String> batchFactory(
            ConsumerFactory<String, String> consumerFactory, KafkaTemplate<String, String> template, int concurrency) {
        var f = new ConcurrentKafkaListenerContainerFactory<String, String>();
        f.setConsumerFactory(consumerFactory);
        f.setBatchListener(true);
        f.setConcurrency(concurrency);
        f.getContainerProperties().setAckMode(ContainerProperties.AckMode.MANUAL);
        f.setCommonErrorHandler(deadLetterHandler(template));
        return f;
    }

    private DefaultErrorHandler deadLetterHandler(KafkaTemplate<String, String> template) {
        var recoverer = new DeadLetterPublishingRecoverer(template,
                (rec, ex) -> new TopicPartition(Topics.DEAD_LETTER, -1));
        return new DefaultErrorHandler(recoverer, new FixedBackOff(2000L, 3));
    }
}
