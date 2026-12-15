package si.leadorbit.mail.send;

import java.time.Instant;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.ConcurrentHashMap;

import org.springframework.stereotype.Component;

import si.leadorbit.mail.config.MailProperties;
import si.leadorbit.mail.tenant.TenantRecord;
import si.leadorbit.mail.tenant.TenantRepository;

/**
 * Short-lived cache of jobs and tenants for the senders, so a million sends do not mean a million extra reads.
 * A pause or cancel reaches the senders on other instances within {@code mail.sending.job-cache-ttl}; the
 * database claim keeps that window harmless for a cancel (claimed rows are already SKIPPED).
 */
@Component
public class SendContext {

    private record Entry<T>(T value, Instant at) {
    }

    private final JobRepository jobs;
    private final TenantRepository tenants;
    private final MailProperties props;
    private final Map<String, Entry<JobRecord>> jobCache = new ConcurrentHashMap<>();
    private final Map<String, Entry<TenantRecord>> tenantCache = new ConcurrentHashMap<>();

    public SendContext(JobRepository jobs, TenantRepository tenants, MailProperties props) {
        this.jobs = jobs;
        this.tenants = tenants;
        this.props = props;
    }

    private boolean fresh(Entry<?> e) {
        return e != null && e.at().plus(props.sending().jobCacheTtl()).isAfter(Instant.now());
    }

    public Optional<JobRecord> job(String id) {
        var e = jobCache.get(id);
        if (!fresh(e)) {
            var j = jobs.find(id).orElse(null);
            if (j == null) {
                jobCache.remove(id);
                return Optional.empty();
            }
            e = new Entry<>(j, Instant.now());
            jobCache.put(id, e);
        }
        return Optional.of(e.value());
    }

    public Optional<TenantRecord> tenant(String organizationId) {
        var e = tenantCache.get(organizationId);
        if (!fresh(e)) {
            var t = tenants.find(organizationId).orElse(null);
            if (t == null) {
                return Optional.empty();
            }
            e = new Entry<>(t, Instant.now());
            tenantCache.put(organizationId, e);
        }
        return Optional.of(e.value());
    }

    public void forgetJob(String id) {
        jobCache.remove(id);
    }

    public void forgetTenant(String organizationId) {
        tenantCache.remove(organizationId);
    }
}
