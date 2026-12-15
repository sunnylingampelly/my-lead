package si.leadorbit.mail.send;

import static org.assertj.core.api.Assertions.assertThat;

import java.time.Duration;
import java.time.Instant;
import java.util.List;
import java.util.Map;

import org.junit.jupiter.api.Test;

import com.fasterxml.jackson.databind.ObjectMapper;

import si.leadorbit.mail.config.MailProperties;
import si.leadorbit.mail.ses.SimulatedSesClient;
import si.leadorbit.mail.tenant.TenantRecord;
import software.amazon.awssdk.core.exception.SdkClientException;
import software.amazon.awssdk.services.sesv2.model.*;

public class MessageSenderTest {

    public static MailProperties props(String unsubscribeUrl, String secret) {
        return new MailProperties("tok",
                new MailProperties.Aws("ap-south-1", "123456789012", null),
                new MailProperties.Ses("simulation", "leadorbit", "arn:none", "arn:standard", "arn:strict", "bounce",
                        null, null, null),
                new MailProperties.Kafka(6, 1, 1,
                        (short) 1),
                new MailProperties.S3("bucket", "recipients"),
                new MailProperties.Sqs(null, null, 1, 6),
                new MailProperties.Sending(1000, 20, 14, 0.9, 16, Duration.ofSeconds(5), unsubscribeUrl, secret),
                new MailProperties.Events(null, List.of("SEND")));
    }

    static final TenantRecord TENANT = new TenantRecord("11111111-1111-1111-1111-111111111111",
            "leadorbit-11111111-1111-1111-1111-111111111111", "arn:t", "standard", "TENANT", "ENABLED", null,
            Instant.now());

    static JobRecord job(JobRecord.Stream stream) {
        return new JobRecord("job-1", TENANT.organizationId(), "k", null, stream, "leadorbit-x-marketing",
                "news@acme.in", "Acme \"Deals\"", "help@acme.in", "Hi {{first_name|there}}",
                "<p>Hello {{first_name}} <a href=\"{{unsubscribe_url}}\">unsubscribe</a></p>", "Hello {{first_name}}",
                Map.of("campaign", "diwali 2026!"), "inline", JobRecord.Status.SENDING, 1, 0, 0, null, Instant.now(), null);
    }

    @Test
    void buildsATenantScopedRequestWithOneClickUnsubscribe() throws Exception {
        var sender = new MessageSender(new SimulatedSesClient(), new ObjectMapper(),
                new UnsubscribeLinks(props("https://api.leadorbit.si/u", "s3cret")));
        var req = sender.build(TENANT, job(JobRecord.Stream.MARKETING),
                new MessageRepository.Claimed("job-1", 7, "asha@example.com", "{\"first_name\":\"Asha\"}", 1));

        assertThat(req.tenantName()).isEqualTo(TENANT.sesTenantName());
        assertThat(req.configurationSetName()).isEqualTo("leadorbit-x-marketing");
        assertThat(req.fromEmailAddress()).isEqualTo("\"Acme 'Deals'\" <news@acme.in>");
        assertThat(req.replyToAddresses()).containsExactly("help@acme.in");
        assertThat(req.content().simple().subject().data()).isEqualTo("Hi Asha");
        assertThat(req.content().simple().body().html().data()).contains("Hello Asha").contains("https://api.leadorbit.si/u?t=");
        assertThat(req.content().simple().headers()).extracting(MessageHeader::name)
                .containsExactly("List-Unsubscribe", "List-Unsubscribe-Post");
        assertThat(req.emailTags()).extracting(MessageTag::name).contains("lo_org", "lo_job", "lo_seq", "campaign");
        assertThat(req.emailTags()).filteredOn(t -> t.name().equals("campaign")).first()
                .extracting(MessageTag::value).isEqualTo("diwali_2026_");
    }

    @Test
    void transactionalMailHasNoUnsubscribeHeader() throws Exception {
        var sender = new MessageSender(new SimulatedSesClient(), new ObjectMapper(),
                new UnsubscribeLinks(props("https://api.leadorbit.si/u", "s3cret")));
        var req = sender.build(TENANT, job(JobRecord.Stream.TRANSACTIONAL),
                new MessageRepository.Claimed("job-1", 1, "a@example.com", null, 1));
        assertThat(req.content().simple().headers()).isEmpty();
        assertThat(req.content().simple().subject().data()).isEqualTo("Hi there");
    }

    @Test
    void simulatedRejectionFailsTheMessage() {
        var sender = new MessageSender(new SimulatedSesClient(), new ObjectMapper(), new UnsubscribeLinks(props(null, null)));
        var out = sender.send(TENANT, job(JobRecord.Stream.MARKETING),
                new MessageRepository.Claimed("job-1", 1, "x+reject@example.com", null, 1));
        assertThat(out.result()).isEqualTo(MessageSender.Result.FAILED);
    }

    @Test
    void classifiesSesErrors() {
        assertThat(MessageSender.classify(TooManyRequestsException.builder().message("slow").build()).result())
                .isEqualTo(MessageSender.Result.RETRY);
        assertThat(MessageSender.classify(LimitExceededException.builder().message("daily").build()).result())
                .isEqualTo(MessageSender.Result.RETRY);
        assertThat(MessageSender.classify(SdkClientException.create("reset")).result())
                .isEqualTo(MessageSender.Result.RETRY);
        assertThat(MessageSender.classify(SendingPausedException.builder().message("paused").build()).result())
                .isEqualTo(MessageSender.Result.PAUSED);
        assertThat(MessageSender.classify(AccountSuspendedException.builder().message("x").build()).result())
                .isEqualTo(MessageSender.Result.PAUSED);
        assertThat(MessageSender.classify(MessageRejectedException.builder().message("bad").build()).result())
                .isEqualTo(MessageSender.Result.FAILED);
        assertThat(MessageSender.classify(MailFromDomainNotVerifiedException.builder().message("mf").build()).result())
                .isEqualTo(MessageSender.Result.FAILED);
        var serverError = (SesV2Exception) SesV2Exception.builder().message("boom").statusCode(503).build();
        assertThat(MessageSender.classify(serverError).result()).isEqualTo(MessageSender.Result.RETRY);
    }

    @Test
    void retryBackoffGrowsAndIsCapped() {
        for (int attempt = 1; attempt <= 10; attempt++) {
            int d = RetryQueue.delaySeconds(attempt);
            assertThat(d).isBetween(1, 900);
        }
        assertThat(RetryQueue.delaySeconds(1)).isBetween(24, 36);
        assertThat(RetryQueue.delaySeconds(9)).isBetween(720, 900);
    }
}
