package si.leadorbit.mail.tenant;

import java.sql.ResultSet;
import java.sql.SQLException;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.Optional;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

@Repository
public class TenantRepository {

    private final JdbcTemplate jdbc;

    public TenantRepository(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    private static TenantRecord map(ResultSet rs, int i) throws SQLException {
        double rate = rs.getDouble("max_send_rate");
        return new TenantRecord(rs.getString("organization_id"), rs.getString("ses_tenant_name"),
                rs.getString("ses_tenant_arn"), rs.getString("reputation_policy"), rs.getString("suppression_scope"),
                rs.getString("sending_status"), rs.wasNull() ? null : rate,
                rs.getTimestamp("created_at").toInstant());
    }

    public Optional<TenantRecord> find(String organizationId) {
        return jdbc.query("SELECT * FROM mail_tenant WHERE organization_id = ?", TenantRepository::map,
                organizationId).stream().findFirst();
    }

    public void insert(TenantRecord t) {
        var now = Timestamp.from(Instant.now());
        jdbc.update("""
                INSERT INTO mail_tenant (organization_id, ses_tenant_name, ses_tenant_arn, reputation_policy,
                    suppression_scope, sending_status, max_send_rate, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                t.organizationId(), t.sesTenantName(), t.sesTenantArn(), t.reputationPolicy(), t.suppressionScope(),
                t.sendingStatus(), t.maxSendRate(), now, now);
    }

    public void updatePolicy(String organizationId, String policy) {
        jdbc.update("UPDATE mail_tenant SET reputation_policy = ?, updated_at = ? WHERE organization_id = ?",
                policy, Timestamp.from(Instant.now()), organizationId);
    }

    public void updateSendingStatus(String organizationId, String status) {
        jdbc.update("UPDATE mail_tenant SET sending_status = ?, updated_at = ? WHERE organization_id = ?",
                status, Timestamp.from(Instant.now()), organizationId);
    }

    public void updateRate(String organizationId, Double rate) {
        jdbc.update("UPDATE mail_tenant SET max_send_rate = ?, updated_at = ? WHERE organization_id = ?",
                rate, Timestamp.from(Instant.now()), organizationId);
    }
}
