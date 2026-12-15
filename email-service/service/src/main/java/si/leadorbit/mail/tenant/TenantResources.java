package si.leadorbit.mail.tenant;

import java.util.Map;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;

import si.leadorbit.mail.config.MailProperties;
import si.leadorbit.mail.web.ApiException;
import software.amazon.awssdk.services.sesv2.SesV2Client;
import software.amazon.awssdk.services.sesv2.model.AlreadyExistsException;
import software.amazon.awssdk.services.sesv2.model.ReputationEntityType;
import software.amazon.awssdk.services.sesv2.model.SendingStatus;

/**
 * Ties SES resources (domain identities, configuration sets) to a tenant and applies the tenant's reputation
 * policy and pause state to each. SES judges reputation per resource, so a tenant-wide action means acting on
 * every resource the tenant owns.
 */
@Component
public class TenantResources {

    private static final Logger log = LoggerFactory.getLogger(TenantResources.class);

    private final SesV2Client ses;
    private final MailProperties props;

    public TenantResources(SesV2Client ses, MailProperties props) {
        this.ses = ses;
        this.props = props;
    }

    /** Policy names the API accepts, mapped to the SES-managed policy ARNs from configuration. */
    public Map<String, String> policies() {
        var s = props.ses();
        return Map.of("none", s.reputationPolicyNone(), "standard", s.reputationPolicyStandard(),
                "strict", s.reputationPolicyStrict());
    }

    public String policyArn(String policy) {
        var arn = policies().get(policy);
        if (arn == null) {
            throw ApiException.invalid("BAD_REPUTATION_POLICY", "reputationPolicy must be none, standard or strict");
        }
        return arn;
    }

    /** Associate, then apply the tenant's policy and pause state. Safe to call again for the same resource. */
    public void attach(TenantRecord tenant, String resourceArn) {
        try {
            ses.createTenantResourceAssociation(b -> b.tenantName(tenant.sesTenantName()).resourceArn(resourceArn));
        } catch (AlreadyExistsException e) {
            log.debug("{} already associated with {}", resourceArn, tenant.sesTenantName());
        }
        applyPolicy(resourceArn, tenant.reputationPolicy());
        if (!tenant.sendingEnabled()) {
            setSending(resourceArn, false);
        }
    }

    public void detach(TenantRecord tenant, String resourceArn) {
        ses.deleteTenantResourceAssociation(b -> b.tenantName(tenant.sesTenantName()).resourceArn(resourceArn));
    }

    public void applyPolicy(String resourceArn, String policy) {
        ses.updateReputationEntityPolicy(b -> b.reputationEntityType(ReputationEntityType.RESOURCE)
                .reputationEntityReference(resourceArn).reputationEntityPolicy(policyArn(policy)));
    }

    public void setSending(String resourceArn, boolean enabled) {
        ses.updateReputationEntityCustomerManagedStatus(b -> b.reputationEntityType(ReputationEntityType.RESOURCE)
                .reputationEntityReference(resourceArn)
                .sendingStatus(enabled ? SendingStatus.ENABLED : SendingStatus.DISABLED));
    }

    /** SES's view of one resource: its policy, who paused it (us or SES) and how bad the findings are. */
    public Map<String, Object> reputation(String resourceArn) {
        var e = ses.getReputationEntity(b -> b.reputationEntityType(ReputationEntityType.RESOURCE)
                .reputationEntityReference(resourceArn)).reputationEntity();
        var out = new java.util.LinkedHashMap<String, Object>();
        out.put("resourceArn", resourceArn);
        out.put("policy", e.reputationManagementPolicy());
        out.put("sendingStatus", e.sendingStatusAggregateAsString());
        out.put("impact", e.reputationImpactAsString());
        if (e.awsSesManagedStatus() != null) {
            out.put("sesStatus", e.awsSesManagedStatus().statusAsString());
            out.put("sesCause", e.awsSesManagedStatus().cause());
        }
        if (e.customerManagedStatus() != null) {
            out.put("ourStatus", e.customerManagedStatus().statusAsString());
        }
        return out;
    }
}
