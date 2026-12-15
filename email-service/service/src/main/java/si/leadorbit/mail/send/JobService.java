package si.leadorbit.mail.send;

import java.time.Duration;
import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.stereotype.Service;
import org.springframework.util.StringUtils;

import si.leadorbit.mail.config.MailProperties;
import si.leadorbit.mail.configset.ConfigurationSetService;
import si.leadorbit.mail.contract.Json;
import si.leadorbit.mail.contract.RecipientFile;
import si.leadorbit.mail.domain.DomainRepository;
import si.leadorbit.mail.tenant.TenantService;
import si.leadorbit.mail.web.ApiException;
import software.amazon.awssdk.core.sync.RequestBody;
import software.amazon.awssdk.services.s3.S3Client;
import software.amazon.awssdk.services.s3.presigner.S3Presigner;

/**
 * Send jobs (one per campaign send). The flow:
 * <ol>
 *   <li>The Lead Orbit API uploads the recipients to S3 (signed URL from {@link #uploadUrl}), one JSON line per
 *       recipient: {@code {"email": "a@b.com", "vars": {"first_name": "Asha"}}}.</li>
 *   <li>It creates the job here and stores the returned job id with its campaign.</li>
 *   <li>The job is saved PENDING and its event goes to SQS ({@link JobDispatcher}); the splitter Lambda reads
 *       the file onto Kafka, and the senders send.</li>
 * </ol>
 * Small sends (up to 1000 recipients, e.g. transactional or a test) may pass the recipients inline; the
 * service writes them to S3 itself, so every job takes the same path.
 */
@Service
public class JobService {

    private static final Logger log = LoggerFactory.getLogger(JobService.class);
    private static final int INLINE_MAX = 1000;

    public record Recipient(String email, Map<String, Object> vars) {
    }

    public record CreateJob(String idempotencyKey, String externalRef, JobRecord.Stream stream, String configurationSet,
                            String fromAddress, String fromName, String replyTo, String subject, String html,
                            String text, Map<String, String> tags, String recipientsS3Key,
                            List<Recipient> recipients) {
    }

    public record UploadUrl(String key, String url, Instant expiresAt) {
    }

    private final JobRepository jobs;
    private final MessageRepository messages;
    private final TenantService tenants;
    private final DomainRepository domains;
    private final ConfigurationSetService configSets;
    private final SendTopics topics;
    private final SendContext context;
    private final JobDispatcher dispatcher;
    private final S3Client s3;
    private final S3Presigner presigner;
    private final MailProperties props;

    public JobService(JobRepository jobs, MessageRepository messages, TenantService tenants, DomainRepository domains,
                      ConfigurationSetService configSets, SendTopics topics, SendContext context,
                      JobDispatcher dispatcher, S3Client s3, S3Presigner presigner, MailProperties props) {
        this.jobs = jobs;
        this.messages = messages;
        this.tenants = tenants;
        this.domains = domains;
        this.configSets = configSets;
        this.topics = topics;
        this.context = context;
        this.dispatcher = dispatcher;
        this.s3 = s3;
        this.presigner = presigner;
        this.props = props;
    }

    private String keyPrefix(String organizationId) {
        return props.s3().recipientsPrefix() + "/" + organizationId + "/";
    }

    /** A signed PUT URL (1 hour) for a recipients file under the organization's own S3 prefix. */
    public UploadUrl uploadUrl(String organizationId) {
        tenants.require(organizationId);
        String key = keyPrefix(organizationId) + UUID.randomUUID() + ".jsonl";
        var signed = presigner.presignPutObject(b -> b.signatureDuration(Duration.ofHours(1))
                .putObjectRequest(p -> p.bucket(props.s3().bucket()).key(key).contentType("application/x-ndjson")));
        return new UploadUrl(key, signed.url().toString(), signed.expiration());
    }

    public JobRecord create(String organizationId, CreateJob req) {
        var tenant = tenants.require(organizationId);
        if (!StringUtils.hasText(req.idempotencyKey()) || req.idempotencyKey().length() > 100) {
            throw ApiException.invalid("BAD_IDEMPOTENCY_KEY", "idempotencyKey is required (up to 100 characters)");
        }
        var existing = jobs.findByIdempotencyKey(organizationId, req.idempotencyKey());
        if (existing.isPresent()) {
            return existing.get();
        }
        if (!tenant.sendingEnabled()) {
            throw ApiException.conflict("TENANT_PAUSED", "Sending is paused for this organization");
        }
        var stream = req.stream() == null ? JobRecord.Stream.MARKETING : req.stream();
        String from = RecipientFile.normalize(req.fromAddress() == null ? "" : req.fromAddress());
        if (!RecipientFile.validEmail(from)) {
            throw ApiException.invalid("BAD_FROM", "fromAddress must be an email address");
        }
        String fromDomain = from.substring(from.indexOf('@') + 1);
        var domain = domains.findByDomain(fromDomain)
                .filter(d -> d.organizationId().equals(organizationId))
                .orElseThrow(() -> ApiException.invalid("FROM_DOMAIN_NOT_ADDED", fromDomain + " is not one of your sending domains"));
        if (!domain.canSend()) {
            throw ApiException.invalid("FROM_DOMAIN_NOT_VERIFIED", fromDomain + " is not verified yet");
        }
        if (!StringUtils.hasText(req.subject()) || req.subject().length() > 998) {
            throw ApiException.invalid("BAD_SUBJECT", "subject is required (up to 998 characters)");
        }
        if (!StringUtils.hasText(req.html()) && !StringUtils.hasText(req.text())) {
            throw ApiException.invalid("NO_BODY", "html or text is required");
        }
        String setName = StringUtils.hasText(req.configurationSet()) ? req.configurationSet() : stream.name().toLowerCase();
        String sesSet = configSets.get(organizationId, setName).sesName();
        Map<String, String> tags = req.tags() == null ? Map.of() : req.tags();
        if (tags.size() > 10 || tags.keySet().stream().anyMatch(k -> k.startsWith("lo_"))) {
            throw ApiException.invalid("BAD_TAGS", "At most 10 tags, and names may not start with lo_");
        }

        boolean inline = req.recipients() != null;
        if (inline == StringUtils.hasText(req.recipientsS3Key())) {
            throw ApiException.invalid("RECIPIENTS", "Give either recipients (up to 1000) or recipientsS3Key");
        }
        String key;
        if (inline) {
            key = uploadInline(organizationId, req.recipients());
        } else {
            key = req.recipientsS3Key();
            if (!key.startsWith(keyPrefix(organizationId)) || key.contains("..")) {
                throw ApiException.invalid("RECIPIENTS_KEY", "recipientsS3Key must be under " + keyPrefix(organizationId));
            }
        }

        var job = new JobRecord(UUID.randomUUID().toString(), organizationId, req.idempotencyKey(), req.externalRef(),
                stream, sesSet, from, req.fromName(), req.replyTo(), req.subject(), req.html(), req.text(), tags, key,
                JobRecord.Status.PENDING, 0, 0, 0, null, Instant.now(), null);
        try {
            jobs.insert(job);
        } catch (DuplicateKeyException e) {
            return jobs.findByIdempotencyKey(organizationId, req.idempotencyKey()).orElseThrow();
        }
        try {
            dispatcher.dispatch(job);
        } catch (RuntimeException e) {
            // The job is saved: maintenance sends the event again if it never started.
            log.warn("Job {} saved but its event did not reach SQS yet: {}", job.id(), e.getMessage());
        }
        return jobs.find(job.id()).orElseThrow();
    }

    /** Write inline recipients to S3 as the same JSON-lines file a campaign upload would be. */
    private String uploadInline(String organizationId, List<Recipient> recipients) {
        if (recipients.isEmpty() || recipients.size() > INLINE_MAX) {
            throw ApiException.invalid("RECIPIENTS", "recipients must have 1 to " + INLINE_MAX + " entries");
        }
        var body = new StringBuilder();
        int valid = 0;
        for (var r : recipients) {
            String email = RecipientFile.normalize(r.email());
            if (RecipientFile.validEmail(email)) {
                valid++;
            }
            var line = new LinkedHashMap<String, Object>();
            line.put("email", r.email());
            if (r.vars() != null && !r.vars().isEmpty()) {
                line.put("vars", r.vars());
            }
            body.append(Json.write(line)).append('\n');
        }
        if (valid == 0) {
            throw ApiException.invalid("RECIPIENTS", "None of the recipients has a valid email address");
        }
        String key = keyPrefix(organizationId) + "inline-" + UUID.randomUUID() + ".jsonl";
        s3.putObject(b -> b.bucket(props.s3().bucket()).key(key).contentType("application/x-ndjson"),
                RequestBody.fromString(body.toString()));
        return key;
    }

    public JobRecord get(String organizationId, String id) {
        return jobs.find(organizationId, id).orElseThrow(() -> ApiException.notFound("Job"));
    }

    public List<JobRecord> list(String organizationId) {
        return jobs.list(organizationId, 50);
    }

    public Map<String, Object> progress(String organizationId, String id) {
        var j = get(organizationId, id);
        var out = new LinkedHashMap<String, Object>();
        out.put("id", j.id());
        out.put("status", j.status());
        out.put("total", j.total());
        out.put("linesRead", j.splitOffset());
        out.put("queued", j.splitProduced());
        out.put("counts", jobs.counts(j.id()));
        out.put("error", j.error());
        out.put("createdAt", j.createdAt());
        out.put("finishedAt", j.finishedAt());
        return out;
    }

    public JobRecord pause(String organizationId, String id) {
        var j = get(organizationId, id);
        if (!jobs.transition(j.id(), List.of(JobRecord.Status.PENDING, JobRecord.Status.SPLITTING,
                JobRecord.Status.SENDING), JobRecord.Status.PAUSED, "Paused by the team")) {
            throw ApiException.conflict("JOB_NOT_RUNNING", "Only a running job can be paused");
        }
        context.forgetJob(j.id());
        return get(organizationId, id);
    }

    /**
     * Resume. The Lambda keeps reading while a job is paused (the senders park what it produces as QUEUED), so
     * resume only has to put the job back where it was and re-queue everything waiting.
     */
    public JobRecord resume(String organizationId, String id) {
        var j = get(organizationId, id);
        if (!tenants.require(organizationId).sendingEnabled()) {
            throw ApiException.conflict("TENANT_PAUSED", "Sending is paused for this organization");
        }
        var to = j.total() > 0 ? JobRecord.Status.SENDING
                : j.splitOffset() > 0 ? JobRecord.Status.SPLITTING : JobRecord.Status.PENDING;
        if (!jobs.transition(j.id(), List.of(JobRecord.Status.PAUSED), to, null)) {
            throw ApiException.conflict("JOB_NOT_PAUSED", "Only a paused job can be resumed");
        }
        context.forgetJob(j.id());
        requeueWaiting(j);
        return get(organizationId, id);
    }

    void requeueWaiting(JobRecord j) {
        int after = -1;
        while (true) {
            var recs = messages.waiting(j.id(), after, 5000);
            if (recs.isEmpty()) {
                return;
            }
            topics.publish(j.stream(), recs);
            after = recs.get(recs.size() - 1).seq();
        }
    }

    public Map<String, Object> cancel(String organizationId, String id) {
        var j = get(organizationId, id);
        if (!jobs.transition(j.id(), List.of(JobRecord.Status.PENDING, JobRecord.Status.SPLITTING,
                JobRecord.Status.SENDING, JobRecord.Status.PAUSED), JobRecord.Status.CANCELLED, "Cancelled by the team")) {
            throw ApiException.conflict("JOB_FINISHED", "The job has already finished");
        }
        context.forgetJob(j.id());
        int skipped = messages.skipRemaining(j.id(), "Cancelled");
        return Map.of("id", j.id(), "status", JobRecord.Status.CANCELLED, "skipped", skipped);
    }
}
