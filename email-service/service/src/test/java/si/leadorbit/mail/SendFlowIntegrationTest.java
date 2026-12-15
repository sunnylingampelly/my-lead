package si.leadorbit.mail;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.when;

import java.io.ByteArrayInputStream;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.CompletableFuture;

import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.context.TestConfiguration;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Primary;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.test.context.bean.override.mockito.MockitoBean;

import si.leadorbit.mail.configset.ConfigSetSettings;
import si.leadorbit.mail.configset.ConfigurationSetService;
import si.leadorbit.mail.contract.JobEvent;
import si.leadorbit.mail.contract.Json;
import si.leadorbit.mail.contract.RecipientFile;
import si.leadorbit.mail.contract.SendRecord;
import si.leadorbit.mail.contract.SplitRequest;
import si.leadorbit.mail.contract.Topics;
import si.leadorbit.mail.domain.DomainService;
import si.leadorbit.mail.send.*;
import si.leadorbit.mail.ses.SimulatedSesClient;
import si.leadorbit.mail.tenant.TenantRecord;
import si.leadorbit.mail.tenant.TenantService;
import si.leadorbit.mail.web.ApiException;
import software.amazon.awssdk.services.sesv2.SesV2Client;

/**
 * The whole flow against a real MariaDB (database leadorbit_mail_it, created if missing) with SES simulated,
 * S3 and SQS in memory and Kafka captured. The test plays the Lambda: it reads the job's SQS event and S3 file
 * with the same contract code the Lambda uses, and hands the records and events to the service.
 */
@SpringBootTest(properties = {
        "spring.datasource.url=jdbc:mariadb://127.0.0.1:3306/leadorbit_mail_it?createDatabaseIfNotExist=true&useBulkStmts=true",
        "spring.kafka.listener.auto-startup=false",
        "spring.kafka.admin.auto-create=false",
        "mail.ses.mode=simulation",
        "mail.internal-token=test-token",
        "mail.sqs.jobs-queue-url=https://sqs.test/000000000000/leadorbit-email-campaign-jobs",
        "mail.sending.unsubscribe-base-url=https://api.example.test/unsubscribe",
        "mail.sending.unsubscribe-secret=test-secret",
})
class SendFlowIntegrationTest {

    @TestConfiguration
    static class Fakes {
        @Bean
        @Primary
        FakeAws.S3 fakeS3() {
            return new FakeAws.S3();
        }

        @Bean
        @Primary
        FakeAws.Sqs fakeSqs() {
            return new FakeAws.Sqs();
        }
    }

    @Autowired TenantService tenants;
    @Autowired ConfigurationSetService configSets;
    @Autowired DomainService domains;
    @Autowired JobService jobs;
    @Autowired SendConsumer consumer;
    @Autowired JobEventListener events;
    @Autowired JobMaintenance maintenance;
    @Autowired SendContext context;
    @Autowired JdbcTemplate jdbc;
    @Autowired SesV2Client ses;
    @Autowired FakeAws.S3 s3;
    @Autowired FakeAws.Sqs sqs;

    @MockitoBean KafkaTemplate<String, String> kafka;
    @MockitoBean RateLimiter limiter;

    private final List<String[]> published = new ArrayList<>();
    private String org;
    private String domain;
    private TenantRecord tenant;

    @BeforeEach
    void setUp() {
        published.clear();
        sqs.sent.clear();
        when(kafka.send(anyString(), anyString(), anyString())).thenAnswer(inv -> {
            published.add(new String[]{inv.getArgument(0), inv.getArgument(2)});
            return CompletableFuture.completedFuture(null);
        });
        org = UUID.randomUUID().toString();
        domain = "t" + UUID.randomUUID().toString().substring(0, 8) + ".example.in";
        tenant = tenants.create(org, "standard", 50.0);
        domains.add(tenant, new DomainService.AddDomain(domain, null, null, null, null, null, null));
    }

    /** What the Lambda does for one SQS event: S3 file -> SendRecords, then SPLIT_DONE. */
    private List<SendRecord> playLambda(int sqsIndex) throws Exception {
        var req = Json.read(sqs.sent.get(sqsIndex).messageBody(), SplitRequest.class);
        var recs = new ArrayList<SendRecord>();
        var res = RecipientFile.split(new ByteArrayInputStream(s3.objects.get(req.bucket() + "/" + req.key())),
                req.jobId(), req.organizationId(), req.startLine(), 1000, (b, n) -> recs.addAll(b), () -> false);
        events.handle(JobEvent.progress(req.jobId(), res.nextLine(), recs.size()));
        events.handle(JobEvent.done(req.jobId(), res.nextLine(), recs.size()));
        return recs;
    }

    private static List<ConsumerRecord<String, String>> asKafka(List<SendRecord> recs) {
        var out = new ArrayList<ConsumerRecord<String, String>>();
        for (var r : recs) {
            out.add(new ConsumerRecord<>(Topics.SEND, 0, out.size(), r.key(), Json.write(r)));
        }
        return out;
    }

    private List<ConsumerRecord<String, String>> republished() {
        var out = new ArrayList<ConsumerRecord<String, String>>();
        for (var p : published) {
            if (p[0].startsWith("mail.send")) {
                out.add(new ConsumerRecord<>(p[0], 0, out.size(), null, p[1]));
            }
        }
        return out;
    }

    private JobService.CreateJob inlineJob(String key, JobRecord.Stream stream, List<JobService.Recipient> to) {
        return new JobService.CreateJob(key, "campaign-1", stream, null, "news@" + domain, "Acme", null,
                "Hi {{first_name|there}}", "<p>Hello {{first_name}}</p>", null, Map.of("campaign", "c1"), null, to);
    }

    private String status(String jobId, int seq) {
        return jdbc.queryForObject("SELECT status FROM mail_message WHERE job_id = ? AND seq = ?", String.class, jobId, seq);
    }

    @Test
    void tenantGetsTwoConfigurationSetsAndAVerifiedDomain() {
        assertThat(configSets.list(org)).extracting(c -> c.name()).containsExactlyInAnyOrder("marketing", "transactional");
        assertThat(domains.list(org)).singleElement().satisfies(d -> {
            assertThat(d.verified()).isTrue();
            assertThat(d.dkimTokens()).hasSize(3);
            assertThat(d.mailFromDomain()).isEqualTo("bounce." + domain);
            assertThat(d.defaultConfigurationSet()).isEqualTo("leadorbit-" + org + "-marketing");
        });
        assertThat(tenants.create(org, null, null).sesTenantName()).isEqualTo(tenant.sesTenantName());
        assertThat(configSets.list(org)).hasSize(2);
    }

    @Test
    void customConfigurationSetCanBeCreatedUpdatedAndDeleted() {
        var created = configSets.create(tenant, "brand-b", ConfigSetSettings.Purpose.MARKETING,
                new ConfigSetSettings("track.brand-b.in", null, null, null, null, null, null, null, null, null, null));
        assertThat(created.settings().customRedirectDomain()).isEqualTo("track.brand-b.in");
        var updated = configSets.update(org, "brand-b",
                new ConfigSetSettings(null, null, "REQUIRE", null, 3600L, null, null, null, null, null, null));
        assertThat(updated.settings().tlsPolicy()).isEqualTo("REQUIRE");
        assertThat(updated.settings().customRedirectDomain()).isEqualTo("track.brand-b.in");
        assertThatThrownBy(() -> configSets.create(tenant, "brand-b", ConfigSetSettings.Purpose.MARKETING, null))
                .isInstanceOf(ApiException.class).hasMessageContaining("already exists");
        assertThatThrownBy(() -> configSets.delete(org, "marketing")).isInstanceOf(ApiException.class);
        configSets.delete(org, "brand-b");
        assertThat(configSets.list(org)).hasSize(2);
    }

    @Test
    void aDomainBelongsToOneOrganization() {
        var other = tenants.create(UUID.randomUUID().toString(), null, null);
        assertThatThrownBy(() -> domains.add(other, new DomainService.AddDomain(domain, null, null, null, null, null, null)))
                .isInstanceOf(ApiException.class).hasMessageContaining("another organization");
        assertThatThrownBy(() -> domains.add(other, new DomainService.AddDomain("gmail.com", null, null, null, null, null, null)))
                .isInstanceOf(ApiException.class);
    }

    @Test
    void campaignFlowProducerSqsLambdaKafkaConsumer() throws Exception {
        long before = ((SimulatedSesClient) ses).sentCount();
        var job = jobs.create(org, inlineJob("k1", JobRecord.Stream.MARKETING, List.of(
                new JobService.Recipient("Asha@Example.com", Map.of("first_name", "Asha")),
                new JobService.Recipient("bounce+reject@example.com", null),
                new JobService.Recipient("asha@example.com", null),
                new JobService.Recipient("not-an-email", null))));

        // the producer side: job saved PENDING, file in S3, one event on the campaign-jobs queue
        assertThat(job.status()).isEqualTo(JobRecord.Status.PENDING);
        assertThat(job.recipientsS3Key()).startsWith("recipients/" + org + "/");
        assertThat(sqs.sent).singleElement().satisfies(m -> {
            assertThat(m.queueUrl()).endsWith("/leadorbit-email-campaign-jobs");
            assertThat(m.messageGroupId()).isNull(); // standard queue
            assertThat(m.messageDeduplicationId()).isNull();
            assertThat(m.messageAttributes().get("jobId").stringValue()).isEqualTo(job.id());
            assertThat(m.messageAttributes().get("organizationId").stringValue()).isEqualTo(org);
        });
        // same idempotency key: same job, no second event
        assertThat(jobs.create(org, inlineJob("k1", JobRecord.Stream.MARKETING, List.of())).id()).isEqualTo(job.id());
        assertThat(sqs.sent).hasSize(1);

        // the Lambda: 3 records (the bad address is dropped), then SPLIT_DONE
        var recs = playLambda(0);
        assertThat(recs).hasSize(3);
        assertThat(jobs.get(org, job.id()).status()).isEqualTo(JobRecord.Status.SENDING);
        assertThat(jobs.get(org, job.id()).total()).isEqualTo(3);

        // the consumer, with the first record delivered twice
        var kafkaRecs = asKafka(recs);
        kafkaRecs.add(kafkaRecs.get(0));
        consumer.process(kafkaRecs);

        assertThat(status(job.id(), 0)).isEqualTo("SENT");
        assertThat(status(job.id(), 1)).isEqualTo("FAILED");
        assertThat(status(job.id(), 2)).isEqualTo("SKIPPED"); // same address as line 0
        assertThat(((SimulatedSesClient) ses).sentCount() - before).isEqualTo(1);

        maintenance.run();
        assertThat(jobs.get(org, job.id()).status()).isEqualTo(JobRecord.Status.COMPLETED);
        assertThat(jobs.progress(org, job.id()).get("counts")).isEqualTo(Map.of("SENT", 1L, "FAILED", 1L, "SKIPPED", 1L));
    }

    @Test
    void jobIsNotCompleteUntilEveryLineHasBeenSeen() throws Exception {
        var job = jobs.create(org, inlineJob("partial", JobRecord.Stream.MARKETING, List.of(
                new JobService.Recipient("a@example.com", null), new JobService.Recipient("b@example.com", null))));
        var recs = playLambda(0);
        consumer.process(asKafka(recs.subList(0, 1)));
        maintenance.run();
        assertThat(jobs.get(org, job.id()).status()).isEqualTo(JobRecord.Status.SENDING);
        consumer.process(asKafka(recs.subList(1, 2)));
        maintenance.run();
        assertThat(jobs.get(org, job.id()).status()).isEqualTo(JobRecord.Status.COMPLETED);
    }

    @Test
    void transactionalJobsCarryTheirStreamAndSet() {
        var job = jobs.create(org, inlineJob("tx1", JobRecord.Stream.TRANSACTIONAL,
                List.of(new JobService.Recipient("a@example.com", null))));
        assertThat(job.configurationSet()).isEqualTo("leadorbit-" + org + "-transactional");
        var req = Json.read(sqs.sent.get(0).messageBody(), SplitRequest.class);
        assertThat(Topics.send(req.stream())).isEqualTo(Topics.SEND_TRANSACTIONAL);
    }

    @Test
    void pausedTenantParksEmailsAndResumeSendsThem() throws Exception {
        var job = jobs.create(org, inlineJob("p1", JobRecord.Stream.MARKETING,
                List.of(new JobService.Recipient("a@example.com", null), new JobService.Recipient("b@example.com", null))));
        var recs = playLambda(0);
        tenants.setSending(org, false);
        context.forgetTenant(org);
        consumer.process(asKafka(recs));
        assertThat(jobs.get(org, job.id()).status()).isEqualTo(JobRecord.Status.PAUSED);
        assertThat(status(job.id(), 0)).isEqualTo("QUEUED");
        assertThat(status(job.id(), 1)).isEqualTo("QUEUED");

        assertThatThrownBy(() -> jobs.resume(org, job.id())).isInstanceOf(ApiException.class);
        tenants.setSending(org, true);
        context.forgetTenant(org);
        published.clear();
        jobs.resume(org, job.id());
        assertThat(jobs.get(org, job.id()).status()).isEqualTo(JobRecord.Status.SENDING);
        assertThat(republished()).hasSize(2);
        consumer.process(republished());
        assertThat(status(job.id(), 0)).isEqualTo("SENT");
        assertThat(status(job.id(), 1)).isEqualTo("SENT");
    }

    @Test
    void cancelSkipsWhatIsLeftAndWhatArrivesLater() throws Exception {
        var job = jobs.create(org, inlineJob("c1", JobRecord.Stream.MARKETING,
                List.of(new JobService.Recipient("a@example.com", null))));
        assertThat(jobs.cancel(org, job.id())).containsEntry("skipped", 0);
        consumer.process(asKafka(playLambda(0)));
        assertThat(status(job.id(), 0)).isEqualTo("SKIPPED");
        assertThatThrownBy(() -> jobs.cancel(org, job.id())).isInstanceOf(ApiException.class);
    }

    @Test
    void unreadableFileFailsTheJob() {
        var job = jobs.create(org, inlineJob("f1", JobRecord.Stream.MARKETING,
                List.of(new JobService.Recipient("a@example.com", null))));
        events.handle(JobEvent.failed(job.id(), "Recipient file not found in S3"));
        assertThat(jobs.get(org, job.id()).status()).isEqualTo(JobRecord.Status.FAILED);
        assertThat(jobs.get(org, job.id()).error()).contains("not found");
    }

    @Test
    void refusesUnknownSenderDomainsForeignFilesAndEmptyLists() {
        var bad = new JobService.CreateJob("x1", null, null, null, "news@unknown-domain.in", null, null, "s", "<p>x</p>",
                null, null, null, List.of(new JobService.Recipient("a@example.com", null)));
        assertThatThrownBy(() -> jobs.create(org, bad)).isInstanceOf(ApiException.class)
                .hasMessageContaining("not one of your sending domains");
        var foreign = new JobService.CreateJob("x2", null, null, null, "news@" + domain, null, null, "s", "<p>x</p>",
                null, null, "recipients/" + UUID.randomUUID() + "/list.jsonl", null);
        assertThatThrownBy(() -> jobs.create(org, foreign)).isInstanceOf(ApiException.class)
                .hasMessageContaining("must be under");
        var empty = inlineJob("x3", JobRecord.Stream.MARKETING, List.of(new JobService.Recipient("nope", null)));
        assertThatThrownBy(() -> jobs.create(org, empty)).isInstanceOf(ApiException.class)
                .hasMessageContaining("valid email");
        assertThat(sqs.sent).isEmpty();
    }
}
