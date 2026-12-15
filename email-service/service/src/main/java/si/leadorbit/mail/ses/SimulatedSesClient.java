package si.leadorbit.mail.ses;

import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicLong;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import software.amazon.awssdk.services.sesv2.SesV2Client;
import software.amazon.awssdk.services.sesv2.model.*;

/**
 * Stands in for Amazon SES when {@code mail.ses.mode} is not {@code live}: nothing leaves the machine.
 * Domains verify at once (so the whole flow can be tried locally), sends return a fake message id, and an
 * address containing {@code +reject} is refused the way SES refuses a message, so failure paths can be tried.
 */
public class SimulatedSesClient implements SesV2Client {

    private static final Logger log = LoggerFactory.getLogger(SimulatedSesClient.class);

    private final Map<String, Tenant> tenants = new ConcurrentHashMap<>();
    private final Map<String, String> mailFrom = new ConcurrentHashMap<>();
    private final Map<String, List<String>> dkimTokens = new ConcurrentHashMap<>();
    private final AtomicLong sent = new AtomicLong();

    @Override
    public String serviceName() {
        return "ses-simulated";
    }

    @Override
    public void close() {
    }

    public long sentCount() {
        return sent.get();
    }

    @Override
    public CreateTenantResponse createTenant(CreateTenantRequest r) {
        if (tenants.containsKey(r.tenantName())) {
            throw AlreadyExistsException.builder().message("Tenant exists").build();
        }
        var t = Tenant.builder().tenantName(r.tenantName()).tenantId(UUID.randomUUID().toString())
                .tenantArn("arn:aws:ses:sim:000000000000:tenant/" + r.tenantName())
                .sendingStatus(SendingStatus.ENABLED).build();
        tenants.put(r.tenantName(), t);
        return CreateTenantResponse.builder().tenantName(t.tenantName()).tenantId(t.tenantId())
                .tenantArn(t.tenantArn()).sendingStatus(SendingStatus.ENABLED).build();
    }

    @Override
    public GetTenantResponse getTenant(GetTenantRequest r) {
        var t = tenants.get(r.tenantName());
        if (t == null) {
            throw NotFoundException.builder().message("No tenant " + r.tenantName()).build();
        }
        return GetTenantResponse.builder().tenant(t).build();
    }

    @Override
    public CreateTenantResourceAssociationResponse createTenantResourceAssociation(
            CreateTenantResourceAssociationRequest r) {
        return CreateTenantResourceAssociationResponse.builder().build();
    }

    @Override
    public DeleteTenantResourceAssociationResponse deleteTenantResourceAssociation(
            DeleteTenantResourceAssociationRequest r) {
        return DeleteTenantResourceAssociationResponse.builder().build();
    }

    @Override
    public PutConfigurationSetReputationOptionsResponse putConfigurationSetReputationOptions(
            PutConfigurationSetReputationOptionsRequest r) {
        return PutConfigurationSetReputationOptionsResponse.builder().build();
    }

    @Override
    public PutTenantSuppressionAttributesResponse putTenantSuppressionAttributes(
            PutTenantSuppressionAttributesRequest r) {
        return PutTenantSuppressionAttributesResponse.builder().build();
    }

    @Override
    public UpdateReputationEntityPolicyResponse updateReputationEntityPolicy(UpdateReputationEntityPolicyRequest r) {
        return UpdateReputationEntityPolicyResponse.builder().build();
    }

    @Override
    public UpdateReputationEntityCustomerManagedStatusResponse updateReputationEntityCustomerManagedStatus(
            UpdateReputationEntityCustomerManagedStatusRequest r) {
        return UpdateReputationEntityCustomerManagedStatusResponse.builder().build();
    }

    @Override
    public GetReputationEntityResponse getReputationEntity(GetReputationEntityRequest r) {
        return GetReputationEntityResponse.builder().reputationEntity(ReputationEntity.builder()
                .reputationEntityReference(r.reputationEntityReference())
                .reputationEntityType(ReputationEntityType.RESOURCE)
                .sendingStatusAggregate(SendingStatus.ENABLED)
                .reputationImpact(RecommendationImpact.LOW).build()).build();
    }

    @Override
    public CreateEmailIdentityResponse createEmailIdentity(CreateEmailIdentityRequest r) {
        var tokens = List.of(rand(), rand(), rand());
        dkimTokens.put(r.emailIdentity(), tokens);
        return CreateEmailIdentityResponse.builder().identityType(IdentityType.DOMAIN)
                .verifiedForSendingStatus(true)
                .dkimAttributes(DkimAttributes.builder().signingEnabled(true).status(DkimStatus.SUCCESS)
                        .tokens(tokens).currentSigningKeyLength(DkimSigningKeyLength.RSA_2048_BIT).build())
                .build();
    }

    @Override
    public GetEmailIdentityResponse getEmailIdentity(GetEmailIdentityRequest r) {
        var tokens = dkimTokens.get(r.emailIdentity());
        if (tokens == null) {
            throw NotFoundException.builder().message("No identity " + r.emailIdentity()).build();
        }
        var mf = mailFrom.get(r.emailIdentity());
        return GetEmailIdentityResponse.builder().identityType(IdentityType.DOMAIN)
                .verifiedForSendingStatus(true).verificationStatus(VerificationStatus.SUCCESS)
                .dkimAttributes(DkimAttributes.builder().signingEnabled(true).status(DkimStatus.SUCCESS)
                        .tokens(tokens).build())
                .mailFromAttributes(mf == null ? null : MailFromAttributes.builder().mailFromDomain(mf)
                        .mailFromDomainStatus(MailFromDomainStatus.SUCCESS)
                        .behaviorOnMxFailure(BehaviorOnMxFailure.USE_DEFAULT_VALUE).build())
                .build();
    }

    @Override
    public DeleteEmailIdentityResponse deleteEmailIdentity(DeleteEmailIdentityRequest r) {
        dkimTokens.remove(r.emailIdentity());
        mailFrom.remove(r.emailIdentity());
        return DeleteEmailIdentityResponse.builder().build();
    }

    @Override
    public PutEmailIdentityMailFromAttributesResponse putEmailIdentityMailFromAttributes(
            PutEmailIdentityMailFromAttributesRequest r) {
        mailFrom.put(r.emailIdentity(), r.mailFromDomain());
        return PutEmailIdentityMailFromAttributesResponse.builder().build();
    }

    @Override
    public PutEmailIdentityConfigurationSetAttributesResponse putEmailIdentityConfigurationSetAttributes(
            PutEmailIdentityConfigurationSetAttributesRequest r) {
        return PutEmailIdentityConfigurationSetAttributesResponse.builder().build();
    }

    @Override
    public CreateConfigurationSetResponse createConfigurationSet(CreateConfigurationSetRequest r) {
        log.info("[simulated SES] configuration set {} created", r.configurationSetName());
        return CreateConfigurationSetResponse.builder().build();
    }

    @Override
    public DeleteConfigurationSetResponse deleteConfigurationSet(DeleteConfigurationSetRequest r) {
        return DeleteConfigurationSetResponse.builder().build();
    }

    @Override
    public PutConfigurationSetTrackingOptionsResponse putConfigurationSetTrackingOptions(
            PutConfigurationSetTrackingOptionsRequest r) {
        return PutConfigurationSetTrackingOptionsResponse.builder().build();
    }

    @Override
    public PutConfigurationSetDeliveryOptionsResponse putConfigurationSetDeliveryOptions(
            PutConfigurationSetDeliveryOptionsRequest r) {
        return PutConfigurationSetDeliveryOptionsResponse.builder().build();
    }

    @Override
    public PutConfigurationSetSendingOptionsResponse putConfigurationSetSendingOptions(
            PutConfigurationSetSendingOptionsRequest r) {
        return PutConfigurationSetSendingOptionsResponse.builder().build();
    }

    @Override
    public PutConfigurationSetVdmOptionsResponse putConfigurationSetVdmOptions(PutConfigurationSetVdmOptionsRequest r) {
        return PutConfigurationSetVdmOptionsResponse.builder().build();
    }

    @Override
    public PutConfigurationSetSuppressionOptionsResponse putConfigurationSetSuppressionOptions(
            PutConfigurationSetSuppressionOptionsRequest r) {
        return PutConfigurationSetSuppressionOptionsResponse.builder().build();
    }

    @Override
    public PutConfigurationSetArchivingOptionsResponse putConfigurationSetArchivingOptions(
            PutConfigurationSetArchivingOptionsRequest r) {
        return PutConfigurationSetArchivingOptionsResponse.builder().build();
    }

    @Override
    public CreateConfigurationSetEventDestinationResponse createConfigurationSetEventDestination(
            CreateConfigurationSetEventDestinationRequest r) {
        return CreateConfigurationSetEventDestinationResponse.builder().build();
    }

    @Override
    public GetAccountResponse getAccount(GetAccountRequest r) {
        return GetAccountResponse.builder().productionAccessEnabled(true).sendingEnabled(true)
                .sendQuota(SendQuota.builder().max24HourSend(5_000_000d).maxSendRate(500d).sentLast24Hours(0d).build())
                .build();
    }

    @Override
    public SendEmailResponse sendEmail(SendEmailRequest r) {
        String to = r.destination().toAddresses().get(0);
        if (to.contains("+reject")) {
            throw MessageRejectedException.builder().message("Simulated rejection for " + to).build();
        }
        sent.incrementAndGet();
        return SendEmailResponse.builder().messageId("sim-" + UUID.randomUUID()).build();
    }

    private static String rand() {
        return UUID.randomUUID().toString().replace("-", "");
    }
}
