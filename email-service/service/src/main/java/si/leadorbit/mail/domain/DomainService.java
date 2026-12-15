package si.leadorbit.mail.domain;

import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.UUID;
import java.util.regex.Pattern;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;
import org.springframework.util.StringUtils;

import si.leadorbit.mail.config.MailProperties;
import si.leadorbit.mail.configset.ConfigSetRecord;
import si.leadorbit.mail.configset.ConfigurationSetService;
import si.leadorbit.mail.ses.AwsArns;
import si.leadorbit.mail.tenant.TenantRecord;
import si.leadorbit.mail.tenant.TenantResources;
import si.leadorbit.mail.web.ApiException;
import software.amazon.awssdk.services.sesv2.SesV2Client;
import software.amazon.awssdk.services.sesv2.model.*;

/**
 * Sending domains. Adding one creates an SES domain identity in the tenant, turns on DKIM (Easy DKIM with
 * 2048-bit keys that SES rotates, or the customer's own key), sets a custom MAIL FROM subdomain so SPF aligns
 * for DMARC, and makes the tenant's marketing configuration set the domain's default.
 */
@Service
public class DomainService {

    private static final Logger log = LoggerFactory.getLogger(DomainService.class);
    private static final Pattern HOST = Pattern.compile("^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\\.)+[a-z]{2,63}$");
    private static final Pattern SELECTOR = Pattern.compile("^[a-z0-9][a-z0-9-]{0,62}$");
    private static final Set<String> FREE_MAIL = Set.of("gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.in",
            "outlook.com", "hotmail.com", "live.com", "msn.com", "icloud.com", "me.com", "aol.com", "proton.me",
            "protonmail.com", "zoho.com", "rediffmail.com", "gmx.com", "yandex.com");

    private final SesV2Client ses;
    private final DomainRepository repo;
    private final ConfigurationSetService configSets;
    private final TenantResources resources;
    private final AwsArns arns;
    private final MailProperties props;

    public DomainService(SesV2Client ses, DomainRepository repo, ConfigurationSetService configSets,
                         TenantResources resources, AwsArns arns, MailProperties props) {
        this.ses = ses;
        this.repo = repo;
        this.configSets = configSets;
        this.resources = resources;
        this.arns = arns;
        this.props = props;
    }

    /**
     * @param dkimMode       EASY_DKIM (default) or BYODKIM
     * @param selector       BYODKIM only: the DKIM selector
     * @param privateKey     BYODKIM only: base64 PKCS#1/PKCS#8 RSA private key; passed to SES, never stored
     * @param publicKey      BYODKIM only: the matching public key, shown back as the TXT record
     * @param configSetName  the tenant configuration set used when a send names none (default marketing)
     */
    public record AddDomain(String domain, String dkimMode, String selector, String privateKey, String publicKey,
                            Boolean customMailFrom, String configSetName) {
    }

    public List<DomainRecord> list(String organizationId) {
        return repo.list(organizationId);
    }

    public DomainRecord get(String organizationId, String id) {
        return repo.find(organizationId, id).orElseThrow(() -> ApiException.notFound("Domain"));
    }

    public DomainRecord add(TenantRecord tenant, AddDomain req) {
        String domain = normalize(req.domain());
        if (FREE_MAIL.contains(domain)) {
            throw ApiException.invalid("FREE_MAIL_DOMAIN",
                    domain + " belongs to a mail provider; send from a domain you own");
        }
        var existing = repo.findByDomain(domain);
        if (existing.isPresent()) {
            throw existing.get().organizationId().equals(tenant.organizationId())
                    ? ApiException.conflict("DOMAIN_EXISTS", domain + " is already added")
                    : ApiException.conflict("DOMAIN_TAKEN", domain + " is in use by another organization");
        }
        boolean byo = "BYODKIM".equalsIgnoreCase(req.dkimMode());
        if (byo && (req.selector() == null || !SELECTOR.matcher(req.selector()).matches()
                || !StringUtils.hasText(req.privateKey()) || !StringUtils.hasText(req.publicKey()))) {
            throw ApiException.invalid("BAD_BYODKIM", "BYODKIM needs selector, privateKey and publicKey");
        }
        ConfigSetRecord set = configSets.get(tenant.organizationId(),
                StringUtils.hasText(req.configSetName()) ? req.configSetName() : "marketing");

        var dkim = byo
                ? DkimSigningAttributes.builder().domainSigningSelector(req.selector())
                        .domainSigningPrivateKey(req.privateKey()).build()
                : DkimSigningAttributes.builder().nextSigningKeyLength(DkimSigningKeyLength.RSA_2048_BIT).build();

        List<String> tokens;
        String dkimStatus;
        boolean verified;
        try {
            var res = ses.createEmailIdentity(b -> b.emailIdentity(domain).dkimSigningAttributes(dkim)
                    .configurationSetName(set.sesName())
                    .tags(Tag.builder().key("leadorbit:organization").value(tenant.organizationId()).build()));
            tokens = res.dkimAttributes() == null ? List.of() : res.dkimAttributes().tokens();
            dkimStatus = res.dkimAttributes() == null ? "PENDING" : res.dkimAttributes().statusAsString();
            verified = Boolean.TRUE.equals(res.verifiedForSendingStatus());
        } catch (AlreadyExistsException e) {
            // Left over from an attempt that did not finish; read it instead of failing.
            var cur = ses.getEmailIdentity(b -> b.emailIdentity(domain));
            tokens = cur.dkimAttributes() == null ? List.of() : cur.dkimAttributes().tokens();
            dkimStatus = cur.dkimAttributes() == null ? "PENDING" : cur.dkimAttributes().statusAsString();
            verified = Boolean.TRUE.equals(cur.verifiedForSendingStatus());
        }

        String mailFrom = null;
        if (!Boolean.FALSE.equals(req.customMailFrom())) {
            mailFrom = props.ses().mailFromSubdomain() + "." + domain;
            String mf = mailFrom;
            ses.putEmailIdentityMailFromAttributes(b -> b.emailIdentity(domain).mailFromDomain(mf)
                    .behaviorOnMxFailure(BehaviorOnMxFailure.USE_DEFAULT_VALUE));
        }

        String arn = arns.identity(domain);
        resources.attach(tenant, arn);

        var rec = new DomainRecord(UUID.randomUUID().toString(), tenant.organizationId(), domain, arn,
                byo ? "BYODKIM" : "EASY_DKIM", byo ? req.selector() : null, byo ? req.publicKey() : null,
                tokens == null ? List.of() : tokens, dkimStatus, verified, mailFrom, mailFrom == null ? null : "PENDING",
                set.sesName(), null, Instant.now());
        repo.insert(rec);
        log.info("Domain {} added for {}", domain, tenant.organizationId());
        return rec;
    }

    /** Ask SES for the current verification state and save it. */
    public DomainRecord refresh(String organizationId, String id) {
        var d = get(organizationId, id);
        check(d);
        return get(organizationId, id);
    }

    private void check(DomainRecord d) {
        var cur = ses.getEmailIdentity(b -> b.emailIdentity(d.domain()));
        var dk = cur.dkimAttributes();
        String mfStatus = cur.mailFromAttributes() == null ? null : cur.mailFromAttributes().mailFromDomainStatusAsString();
        repo.updateStatus(d.id(), dk == null || dk.tokens() == null ? d.dkimTokens() : dk.tokens(),
                dk == null ? "PENDING" : dk.statusAsString(), Boolean.TRUE.equals(cur.verifiedForSendingStatus()),
                d.mailFromDomain() == null ? null : mfStatus);
    }

    /** Re-check unverified domains every 5 minutes so the customer does not have to press a button. */
    @Scheduled(fixedDelayString = "PT5M", initialDelayString = "PT1M")
    public void recheckPending() {
        for (var d : repo.pending(50)) {
            try {
                check(d);
            } catch (NotFoundException e) {
                log.warn("Domain {} is no longer in SES", d.domain());
            } catch (SesV2Exception e) {
                log.warn("Re-check of {} failed: {}", d.domain(), e.awsErrorDetails().errorMessage());
            }
        }
    }

    public DomainRecord setDefaultConfigSet(String organizationId, String id, String setName) {
        var d = get(organizationId, id);
        var set = configSets.get(organizationId, setName);
        ses.putEmailIdentityConfigurationSetAttributes(b -> b.emailIdentity(d.domain())
                .configurationSetName(set.sesName()));
        repo.updateDefaultConfigSet(d.id(), set.sesName());
        return get(organizationId, id);
    }

    public void delete(TenantRecord tenant, String id) {
        var d = get(tenant.organizationId(), id);
        try {
            resources.detach(tenant, d.identityArn());
        } catch (NotFoundException e) {
            log.debug("{} was not associated", d.identityArn());
        }
        try {
            ses.deleteEmailIdentity(b -> b.emailIdentity(d.domain()));
        } catch (NotFoundException e) {
            log.debug("{} was already gone from SES", d.domain());
        }
        repo.delete(d.id());
    }

    /** The records to add at the DNS provider. */
    public List<DnsRecord> dnsRecords(DomainRecord d) {
        var out = new ArrayList<DnsRecord>();
        if ("BYODKIM".equals(d.dkimMode())) {
            out.add(new DnsRecord("DKIM", "TXT", d.dkimSelector() + "._domainkey." + d.domain(),
                    "v=DKIM1; k=rsa; p=" + d.dkimPublicKey(), true));
        } else {
            for (String t : d.dkimTokens()) {
                out.add(new DnsRecord("DKIM", "CNAME", t + "._domainkey." + d.domain(), t + ".dkim.amazonses.com", true));
            }
        }
        if (d.mailFromDomain() != null) {
            out.add(new DnsRecord("MAIL_FROM_MX", "MX", d.mailFromDomain(),
                    "10 feedback-smtp." + props.aws().region() + ".amazonses.com", true));
            out.add(new DnsRecord("MAIL_FROM_SPF", "TXT", d.mailFromDomain(), "v=spf1 include:amazonses.com ~all", true));
        }
        out.add(new DnsRecord("DMARC", "TXT", "_dmarc." + d.domain(), "v=DMARC1; p=none;", false));
        return out;
    }

    static String normalize(String raw) {
        if (raw == null) {
            throw ApiException.invalid("BAD_DOMAIN", "domain is required");
        }
        String d = raw.trim().toLowerCase(Locale.ROOT);
        if (d.endsWith(".")) {
            d = d.substring(0, d.length() - 1);
        }
        if (!HOST.matcher(d).matches()) {
            throw ApiException.invalid("BAD_DOMAIN", "domain must look like example.com");
        }
        return d;
    }
}
