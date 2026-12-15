package si.leadorbit.mail.configset;

import java.time.Instant;

public record ConfigSetRecord(
        String id,
        String organizationId,
        String name,
        ConfigSetSettings.Purpose purpose,
        String sesName,
        String arn,
        ConfigSetSettings settings,
        boolean eventsEnabled,
        Instant createdAt) {
}
