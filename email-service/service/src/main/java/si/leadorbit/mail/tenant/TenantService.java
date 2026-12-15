package si.leadorbit.mail.tenant;

import java.time.Instant;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.regex.Pattern;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;

import si.leadorbit.mail.config.MailProperties;
import si.leadorbit.mail.configset.ConfigSetRecord;
import si.leadorbit.mail.configset.ConfigSetRepository;
import si.leadorbit.mail.configset.ConfigSetSettings;
import si.leadorbit.mail.configset.ConfigurationSetService;
import si.leadorbit.mail.domain.DomainRepository;
import si.leadorbit.mail.web.ApiException;
import software.amazon.awssdk.services.sesv2.SesV2Client;
import software.amazon.awssdk.services.sesv2.model.AlreadyExistsException;
import software.amazon.awssdk.services.sesv2.model.SuppressionListReason;
import software.amazon.awssdk.services.sesv2.model.SuppressionListScope;
import software.amazon.awssdk.services.sesv2.model.Tag;
import software.amazon.awssdk.services.sesv2.model.TenantSuppressionAttributes;

/**
 * One SES tenant per Lead Orbit organization. A tenant isolates the organization's reputation: when one
 * customer's bounces or complaints get bad, SES (and our reputation policy) pauses that tenant's resources
 * instead of the whole account. Suppression is tenant-scoped, so an address that bounced for one customer is
 * not blocked for the others.
 */
@Service
public class TenantService {

    private static final Logger log = LoggerFactory.getLogger(TenantService.class);
    private static final Pattern ORG_ID = Pattern.compile("^[0-9a-fA-F-]{36}$");

    private final SesV2Client ses;
    private final TenantRepository repo;
    private final TenantResources resources;
    private final ConfigurationSetService configSets;
    private final ConfigSetRepository configSetRepo;
    private final DomainRepository domains;
    private final MailProperties props;

    public TenantService(SesV2Client ses, TenantRepository repo, TenantResources resources,
                         ConfigurationSetService configSets, ConfigSetRepository configSetRepo, DomainRepository domains,
                         MailProperties props) {
        this.ses = ses;
        this.repo = repo;
        this.resources = resources;
        this.configSets = configSets;
        this.configSetRepo = configSetRepo;
        this.domains = domains;
        this.props = props;
    }

    public TenantRecord require(String organizationId) {
        return repo.find(organizationId).orElseThrow(() -> ApiException.notFound("Tenant " + organizationId));
    }

    /**
     * Create the SES tenant and its two default configuration sets. Calling it again for an existing tenant
     * returns it unchanged (and creates a default set that is missing, e.g. after a failure half way).
     */
    public TenantRecord create(String organizationId, String reputationPolicy, Double maxSendRate) {
        if (organizationId == null || !ORG_ID.matcher(organizationId).matches()) {
            throw ApiException.invalid("BAD_ORGANIZATION_ID", "organizationId must be a UUID");
        }
        String policy = reputationPolicy == null ? "standard" : reputationPolicy;
        resources.policyArn(policy);
        if (maxSendRate != null && maxSendRate <= 0) {
            throw ApiException.invalid("BAD_RATE", "maxSendRate must be above 0");
        }

        var tenant = repo.find(organizationId).orElse(null);
        if (tenant == null) {
            String name = props.ses().tenantPrefix() + "-" + organizationId;
            String arn;
            try {
                arn = ses.createTenant(b -> b.tenantName(name)
                        .tags(Tag.builder().key("leadorbit:organization").value(organizationId).build())
                        .suppressionAttributes(TenantSuppressionAttributes.builder()
                                .suppressionScope(SuppressionListScope.TENANT)
                                .suppressedReasons(SuppressionListReason.BOUNCE, SuppressionListReason.COMPLAINT)
                                .build()))
                        .tenantArn();
            } catch (AlreadyExistsException e) {
                arn = ses.getTenant(b -> b.tenantName(name)).tenant().tenantArn();
            }
            tenant = new TenantRecord(organizationId, name, arn, policy, "TENANT", "ENABLED", maxSendRate, Instant.now());
            repo.insert(tenant);
            log.info("SES tenant {} created", name);
        }
        for (var purpose : ConfigSetSettings.Purpose.values()) {
            String setName = purpose.name().toLowerCase();
            if (configSetRepo.find(organizationId, setName).isEmpty()) {
                configSets.create(tenant, setName, purpose, null);
            }
        }
        return tenant;
    }

    /** Our record, SES's tenant state, and SES's reputation view of every resource the tenant owns. */
    public Map<String, Object> status(String organizationId) {
        var t = require(organizationId);
        var out = new LinkedHashMap<String, Object>();
        out.put("tenant", t);
        out.put("sesSendingStatus", ses.getTenant(b -> b.tenantName(t.sesTenantName())).tenant().sendingStatusAsString());
        var reps = new ArrayList<Map<String, Object>>();
        for (String arn : resourceArns(organizationId)) {
            reps.add(resources.reputation(arn));
        }
        out.put("resources", reps);
        return out;
    }

    public TenantRecord setReputationPolicy(String organizationId, String policy) {
        require(organizationId);
        resources.policyArn(policy);
        for (String arn : resourceArns(organizationId)) {
            resources.applyPolicy(arn, policy);
        }
        repo.updatePolicy(organizationId, policy);
        return require(organizationId);
    }

    /**
     * Pause or resume every send for the organization. Our own flag stops the senders at once; the SES status
     * on each resource is the backstop if anything still reaches SES.
     */
    public TenantRecord setSending(String organizationId, boolean enabled) {
        require(organizationId);
        repo.updateSendingStatus(organizationId, enabled ? "ENABLED" : "DISABLED");
        for (String arn : resourceArns(organizationId)) {
            resources.setSending(arn, enabled);
        }
        return require(organizationId);
    }

    public TenantRecord setRate(String organizationId, Double rate) {
        require(organizationId);
        if (rate != null && rate <= 0) {
            throw ApiException.invalid("BAD_RATE", "maxSendRate must be above 0");
        }
        repo.updateRate(organizationId, rate);
        return require(organizationId);
    }

    private List<String> resourceArns(String organizationId) {
        var arns = new ArrayList<String>();
        configSetRepo.list(organizationId).stream().map(ConfigSetRecord::arn).forEach(arns::add);
        domains.list(organizationId).forEach(d -> arns.add(d.identityArn()));
        return arns;
    }
}
