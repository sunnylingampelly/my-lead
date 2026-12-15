package si.leadorbit.mail.configset;

import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import java.util.regex.Pattern;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import org.springframework.util.StringUtils;

import si.leadorbit.mail.config.MailProperties;
import si.leadorbit.mail.ses.AwsArns;
import si.leadorbit.mail.tenant.TenantRecord;
import si.leadorbit.mail.tenant.TenantRepository;
import si.leadorbit.mail.tenant.TenantResources;
import si.leadorbit.mail.web.ApiException;
import software.amazon.awssdk.services.sesv2.SesV2Client;
import software.amazon.awssdk.services.sesv2.model.*;

/**
 * Configuration sets per tenant. Each tenant gets two at creation: {@code marketing} and {@code transactional},
 * so bulk mail and receipts/login codes never share an IP pool, suppression rule or reputation. A tenant can
 * add more (for example one per brand with its own tracking domain).
 *
 * <p>SES name: {@code {prefix}-{organizationId}-{name}}, at most 64 characters, unique in the AWS account.
 */
@Service
public class ConfigurationSetService {

    private static final Logger log = LoggerFactory.getLogger(ConfigurationSetService.class);
    private static final Pattern NAME = Pattern.compile("^[a-z0-9][a-z0-9-]{0,19}$");
    public static final String EVENT_DESTINATION = "leadorbit-events";

    private final SesV2Client ses;
    private final ConfigSetRepository repo;
    private final TenantRepository tenants;
    private final TenantResources resources;
    private final AwsArns arns;
    private final MailProperties props;

    public ConfigurationSetService(SesV2Client ses, ConfigSetRepository repo, TenantRepository tenants,
                                   TenantResources resources, AwsArns arns, MailProperties props) {
        this.ses = ses;
        this.repo = repo;
        this.tenants = tenants;
        this.resources = resources;
        this.arns = arns;
        this.props = props;
    }

    public List<ConfigSetRecord> list(String organizationId) {
        return repo.list(organizationId);
    }

    public ConfigSetRecord get(String organizationId, String name) {
        return repo.find(organizationId, name).orElseThrow(() -> ApiException.notFound("Configuration set " + name));
    }

    public ConfigSetRecord create(TenantRecord tenant, String name, ConfigSetSettings.Purpose purpose,
                                  ConfigSetSettings overrides) {
        if (name == null || !NAME.matcher(name).matches()) {
            throw ApiException.invalid("BAD_NAME", "name must be 1-20 lowercase letters, digits or hyphens");
        }
        if (repo.find(tenant.organizationId(), name).isPresent()) {
            throw ApiException.conflict("CONFIG_SET_EXISTS", "A configuration set named " + name + " already exists");
        }
        var settings = ConfigSetSettings.defaults(purpose, props).merge(overrides).validate();
        String sesName = props.ses().tenantPrefix() + "-" + tenant.organizationId() + "-" + name;
        String arn = arns.configurationSet(sesName);

        try {
            ses.createConfigurationSet(buildCreateRequest(sesName, tenant.organizationId(), purpose, settings));
        } catch (AlreadyExistsException e) {
            // A previous attempt created it in SES but did not get as far as saving it; bring it to the wanted state.
            log.info("Configuration set {} already in SES, updating it", sesName);
            applyAll(sesName, settings);
        }
        resources.attach(tenant, arn);
        boolean events = attachEventsIfConfigured(sesName);

        var rec = new ConfigSetRecord(UUID.randomUUID().toString(), tenant.organizationId(), name, purpose, sesName,
                arn, settings, events, Instant.now());
        repo.insert(rec);
        return rec;
    }

    /** Partial update: only the given fields change, each through its own SES call. */
    public ConfigSetRecord update(String organizationId, String name, ConfigSetSettings patch) {
        var cur = get(organizationId, name);
        var next = cur.settings().merge(patch).validate();
        applyAll(cur.sesName(), next);
        repo.updateSettings(cur.id(), next);
        return new ConfigSetRecord(cur.id(), cur.organizationId(), cur.name(), cur.purpose(), cur.sesName(),
                cur.arn(), next, cur.eventsEnabled(), cur.createdAt());
    }

    public void delete(String organizationId, String name) {
        var cur = get(organizationId, name);
        if (cur.name().equals("marketing") || cur.name().equals("transactional")) {
            throw ApiException.conflict("CONFIG_SET_REQUIRED", "The marketing and transactional sets cannot be deleted");
        }
        var tenant = tenants.find(organizationId).orElseThrow(() -> ApiException.notFound("Tenant"));
        try {
            resources.detach(tenant, cur.arn());
        } catch (NotFoundException e) {
            log.debug("{} was not associated", cur.arn());
        }
        try {
            ses.deleteConfigurationSet(b -> b.configurationSetName(cur.sesName()));
        } catch (NotFoundException e) {
            log.debug("{} was already gone from SES", cur.sesName());
        }
        repo.delete(cur.id());
    }

    /** Turn on event publishing for a set made before {@code mail.events.sns-topic-arn} was configured. */
    public ConfigSetRecord enableEvents(String organizationId, String name) {
        var cur = get(organizationId, name);
        if (!StringUtils.hasText(props.events().snsTopicArn())) {
            throw ApiException.conflict("EVENTS_NOT_CONFIGURED", "mail.events.sns-topic-arn is not set");
        }
        if (!cur.eventsEnabled()) {
            attachEventsIfConfigured(cur.sesName());
            repo.markEventsEnabled(cur.id());
        }
        return get(organizationId, name);
    }

    static CreateConfigurationSetRequest buildCreateRequest(String sesName, String organizationId,
                                                            ConfigSetSettings.Purpose purpose, ConfigSetSettings s) {
        var b = CreateConfigurationSetRequest.builder()
                .configurationSetName(sesName)
                .deliveryOptions(delivery(s))
                .reputationOptions(ReputationOptions.builder().reputationMetricsEnabled(s.reputationMetrics()).build())
                .sendingOptions(SendingOptions.builder().sendingEnabled(s.sendingEnabled()).build())
                .suppressionOptions(SuppressionOptions.builder().suppressedReasonsWithStrings(s.suppressedReasons()).build())
                .vdmOptions(vdm(s))
                .tags(Tag.builder().key("leadorbit:organization").value(organizationId).build(),
                        Tag.builder().key("leadorbit:purpose").value(purpose.name().toLowerCase()).build());
        if (s.customRedirectDomain() != null) {
            b.trackingOptions(TrackingOptions.builder().customRedirectDomain(s.customRedirectDomain())
                    .httpsPolicy(s.httpsPolicy()).build());
        }
        if (s.archiveArn() != null) {
            b.archivingOptions(ArchivingOptions.builder().archiveArn(s.archiveArn()).build());
        }
        return b.build();
    }

    private static DeliveryOptions delivery(ConfigSetSettings s) {
        return DeliveryOptions.builder().tlsPolicy(s.tlsPolicy()).sendingPoolName(s.sendingPoolName())
                .maxDeliverySeconds(s.maxDeliverySeconds()).build();
    }

    private static VdmOptions vdm(ConfigSetSettings s) {
        return VdmOptions.builder()
                .dashboardOptions(DashboardOptions.builder()
                        .engagementMetrics(s.engagementMetrics() ? FeatureStatus.ENABLED : FeatureStatus.DISABLED).build())
                .guardianOptions(GuardianOptions.builder()
                        .optimizedSharedDelivery(s.optimizedSharedDelivery() ? FeatureStatus.ENABLED : FeatureStatus.DISABLED)
                        .build())
                .build();
    }

    private void applyAll(String sesName, ConfigSetSettings s) {
        ses.putConfigurationSetTrackingOptions(b -> b.configurationSetName(sesName)
                .customRedirectDomain(s.customRedirectDomain())
                .httpsPolicy(s.customRedirectDomain() == null ? null : s.httpsPolicy()));
        ses.putConfigurationSetDeliveryOptions(b -> b.configurationSetName(sesName).tlsPolicy(s.tlsPolicy())
                .sendingPoolName(s.sendingPoolName()).maxDeliverySeconds(s.maxDeliverySeconds()));
        ses.putConfigurationSetReputationOptions(b -> b.configurationSetName(sesName)
                .reputationMetricsEnabled(s.reputationMetrics()));
        ses.putConfigurationSetSendingOptions(b -> b.configurationSetName(sesName).sendingEnabled(s.sendingEnabled()));
        ses.putConfigurationSetSuppressionOptions(b -> b.configurationSetName(sesName)
                .suppressedReasonsWithStrings(s.suppressedReasons()));
        ses.putConfigurationSetVdmOptions(b -> b.configurationSetName(sesName).vdmOptions(vdm(s)));
        ses.putConfigurationSetArchivingOptions(b -> b.configurationSetName(sesName).archiveArn(s.archiveArn()));
    }

    /** SES events (send, delivery, bounce, complaint, open, click...) to SNS, for the analytics phase. */
    private boolean attachEventsIfConfigured(String sesName) {
        String topic = props.events().snsTopicArn();
        if (!StringUtils.hasText(topic)) {
            return false;
        }
        var types = new ArrayList<EventType>();
        for (String t : props.events().types()) {
            types.add(EventType.fromValue(t));
        }
        try {
            ses.createConfigurationSetEventDestination(b -> b.configurationSetName(sesName)
                    .eventDestinationName(EVENT_DESTINATION)
                    .eventDestination(EventDestinationDefinition.builder().enabled(true).matchingEventTypes(types)
                            .snsDestination(SnsDestination.builder().topicArn(topic).build()).build()));
        } catch (AlreadyExistsException e) {
            log.debug("Event destination already on {}", sesName);
        }
        return true;
    }
}
