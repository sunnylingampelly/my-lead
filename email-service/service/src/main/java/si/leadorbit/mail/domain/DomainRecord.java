package si.leadorbit.mail.domain;

import java.time.Instant;
import java.util.List;

import com.fasterxml.jackson.annotation.JsonIgnore;

public record DomainRecord(
        String id,
        String organizationId,
        String domain,
        String identityArn,
        String dkimMode,
        String dkimSelector,
        @JsonIgnore String dkimPublicKey,
        List<String> dkimTokens,
        String dkimStatus,
        boolean verified,
        String mailFromDomain,
        String mailFromStatus,
        String defaultConfigurationSet,
        Instant lastCheckedAt,
        Instant createdAt) {

    /** Ready to send: SES verified the domain (DKIM). MAIL FROM is optional for sending but needed for DMARC SPF alignment. */
    public boolean canSend() {
        return verified;
    }
}
