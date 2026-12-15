package si.leadorbit.mail.send;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.regex.Pattern;

import org.springframework.stereotype.Component;
import org.springframework.util.StringUtils;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;

import si.leadorbit.mail.tenant.TenantRecord;
import software.amazon.awssdk.core.exception.SdkClientException;
import software.amazon.awssdk.services.sesv2.SesV2Client;
import software.amazon.awssdk.services.sesv2.model.*;

/**
 * Sends one email through SES with the tenant name and configuration set, so SES files its reputation,
 * suppression and events under the right tenant. Each message carries tags (organization, job, seq) that come
 * back on every SES event, which is how the analytics phase will tie events to rows.
 */
@Component
public class MessageSender {

    private static final TypeReference<Map<String, String>> VARS = new TypeReference<>() {
    };
    private static final Pattern TAG_VALUE = Pattern.compile("[^A-Za-z0-9_.\\-]");

    public enum Result {
        SENT, RETRY, FAILED, PAUSED
    }

    public record Outcome(Result result, String sesMessageId, String error) {
    }

    private final SesV2Client ses;
    private final ObjectMapper json;
    private final UnsubscribeLinks unsubscribe;

    public MessageSender(SesV2Client ses, ObjectMapper json, UnsubscribeLinks unsubscribe) {
        this.ses = ses;
        this.json = json;
        this.unsubscribe = unsubscribe;
    }

    public Outcome send(TenantRecord tenant, JobRecord job, MessageRepository.Claimed m) {
        SendEmailRequest req;
        try {
            req = build(tenant, job, m);
        } catch (JsonProcessingException e) {
            return new Outcome(Result.FAILED, null, "Bad merge variables: " + e.getOriginalMessage());
        }
        try {
            return new Outcome(Result.SENT, ses.sendEmail(req).messageId(), null);
        } catch (RuntimeException e) {
            return classify(e);
        }
    }

    SendEmailRequest build(TenantRecord tenant, JobRecord job, MessageRepository.Claimed m) throws JsonProcessingException {
        Map<String, String> vars = new HashMap<>();
        if (m.varsJson() != null) {
            vars.putAll(json.readValue(m.varsJson(), VARS));
        }
        vars.put("email", m.email());
        List<MessageHeader> headers = new ArrayList<>();
        if (job.stream() == JobRecord.Stream.MARKETING && unsubscribe.enabled()) {
            String url = unsubscribe.url(job.organizationId(), job.id(), m.email());
            vars.put("unsubscribe_url", url);
            headers.add(MessageHeader.builder().name("List-Unsubscribe").value("<" + url + ">").build());
            headers.add(MessageHeader.builder().name("List-Unsubscribe-Post").value("List-Unsubscribe=One-Click").build());
        }

        var body = Body.builder();
        if (job.html() != null) {
            body.html(Content.builder().charset("UTF-8").data(Renderer.render(job.html(), vars, true)).build());
        }
        if (job.textBody() != null) {
            body.text(Content.builder().charset("UTF-8").data(Renderer.render(job.textBody(), vars, false)).build());
        }
        var message = Message.builder()
                .subject(Content.builder().charset("UTF-8").data(Renderer.render(job.subject(), vars, false)).build())
                .body(body.build())
                .headers(headers)
                .build();

        List<MessageTag> tags = new ArrayList<>();
        tags.add(tag("lo_org", job.organizationId()));
        tags.add(tag("lo_job", job.id()));
        tags.add(tag("lo_seq", String.valueOf(m.seq())));
        tags.add(tag("lo_stream", job.stream().name().toLowerCase()));
        job.tags().forEach((k, v) -> tags.add(tag(k, v)));

        String from = StringUtils.hasText(job.fromName())
                ? "\"" + job.fromName().replace("\"", "'") + "\" <" + job.fromAddress() + ">"
                : job.fromAddress();
        var b = SendEmailRequest.builder()
                .fromEmailAddress(from)
                .destination(Destination.builder().toAddresses(m.email()).build())
                .content(EmailContent.builder().simple(message).build())
                .configurationSetName(job.configurationSet())
                .tenantName(tenant.sesTenantName())
                .emailTags(tags);
        if (StringUtils.hasText(job.replyTo())) {
            b.replyToAddresses(job.replyTo());
        }
        return b.build();
    }

    private static MessageTag tag(String name, String value) {
        String n = TAG_VALUE.matcher(name).replaceAll("_");
        String v = TAG_VALUE.matcher(value == null ? "" : value).replaceAll("_");
        return MessageTag.builder().name(n.substring(0, Math.min(255, n.length())))
                .value(v.isEmpty() ? "_" : v.substring(0, Math.min(255, v.length()))).build();
    }

    /**
     * Retry: throttling, daily quota, network and SES-side errors. Paused: SES stopped sending for the tenant or
     * account (the job pauses; nothing is lost). Failed: SES refused this message, retrying will not help.
     */
    static Outcome classify(RuntimeException e) {
        if (e instanceof TooManyRequestsException || e instanceof LimitExceededException) {
            return new Outcome(Result.RETRY, null, "SES throttled: " + msg(e));
        }
        if (e instanceof SendingPausedException || e instanceof AccountSuspendedException) {
            return new Outcome(Result.PAUSED, null, "SES paused sending: " + msg(e));
        }
        if (e instanceof MessageRejectedException || e instanceof MailFromDomainNotVerifiedException
                || e instanceof BadRequestException || e instanceof NotFoundException) {
            return new Outcome(Result.FAILED, null, msg(e));
        }
        if (e instanceof SesV2Exception s && s.statusCode() >= 500) {
            return new Outcome(Result.RETRY, null, "SES error " + s.statusCode() + ": " + msg(e));
        }
        if (e instanceof SdkClientException) {
            return new Outcome(Result.RETRY, null, "Network: " + e.getMessage());
        }
        if (e instanceof SesV2Exception) {
            return new Outcome(Result.FAILED, null, msg(e));
        }
        return new Outcome(Result.RETRY, null, e.getClass().getSimpleName() + ": " + e.getMessage());
    }

    private static String msg(RuntimeException e) {
        if (e instanceof SesV2Exception s && s.awsErrorDetails() != null) {
            return s.awsErrorDetails().errorMessage();
        }
        return e.getMessage();
    }
}
