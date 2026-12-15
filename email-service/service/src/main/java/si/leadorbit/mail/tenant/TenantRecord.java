package si.leadorbit.mail.tenant;

import java.time.Instant;

public record TenantRecord(
        String organizationId,
        String sesTenantName,
        String sesTenantArn,
        String reputationPolicy,
        String suppressionScope,
        String sendingStatus,
        Double maxSendRate,
        Instant createdAt) {

    public boolean sendingEnabled() {
        return !"DISABLED".equals(sendingStatus);
    }
}
