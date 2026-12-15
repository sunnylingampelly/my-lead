package si.leadorbit.mail.domain;

import java.sql.ResultSet;
import java.sql.SQLException;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.Arrays;
import java.util.List;
import java.util.Optional;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

@Repository
public class DomainRepository {

    private final JdbcTemplate jdbc;

    public DomainRepository(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    private static DomainRecord map(ResultSet rs, int i) throws SQLException {
        String tokens = rs.getString("dkim_tokens");
        Timestamp checked = rs.getTimestamp("last_checked_at");
        return new DomainRecord(rs.getString("id"), rs.getString("organization_id"), rs.getString("domain"),
                rs.getString("identity_arn"), rs.getString("dkim_mode"), rs.getString("dkim_selector"),
                rs.getString("dkim_public_key"),
                tokens == null || tokens.isEmpty() ? List.of() : Arrays.asList(tokens.split(",")),
                rs.getString("dkim_status"), rs.getBoolean("verified"), rs.getString("mail_from_domain"),
                rs.getString("mail_from_status"), rs.getString("default_configuration_set"),
                checked == null ? null : checked.toInstant(), rs.getTimestamp("created_at").toInstant());
    }

    public List<DomainRecord> list(String organizationId) {
        return jdbc.query("SELECT * FROM mail_domain WHERE organization_id = ? ORDER BY domain", DomainRepository::map,
                organizationId);
    }

    public Optional<DomainRecord> find(String organizationId, String id) {
        return jdbc.query("SELECT * FROM mail_domain WHERE organization_id = ? AND id = ?", DomainRepository::map,
                organizationId, id).stream().findFirst();
    }

    public Optional<DomainRecord> findByDomain(String domain) {
        return jdbc.query("SELECT * FROM mail_domain WHERE domain = ?", DomainRepository::map, domain)
                .stream().findFirst();
    }

    /** Domains not verified yet, for the background re-check. */
    public List<DomainRecord> pending(int limit) {
        return jdbc.query("""
                SELECT * FROM mail_domain
                WHERE verified = FALSE OR (mail_from_domain IS NOT NULL AND mail_from_status <> 'SUCCESS')
                ORDER BY last_checked_at IS NULL DESC, last_checked_at LIMIT ?""", DomainRepository::map, limit);
    }

    public void insert(DomainRecord d) {
        jdbc.update("""
                INSERT INTO mail_domain (id, organization_id, domain, identity_arn, dkim_mode, dkim_selector,
                    dkim_public_key, dkim_tokens, dkim_status, verified, mail_from_domain, mail_from_status,
                    default_configuration_set, last_checked_at, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                d.id(), d.organizationId(), d.domain(), d.identityArn(), d.dkimMode(), d.dkimSelector(),
                d.dkimPublicKey(), String.join(",", d.dkimTokens()), d.dkimStatus(), d.verified(), d.mailFromDomain(),
                d.mailFromStatus(), d.defaultConfigurationSet(), Timestamp.from(Instant.now()),
                Timestamp.from(d.createdAt()));
    }

    public void updateStatus(String id, List<String> tokens, String dkimStatus, boolean verified, String mailFromStatus) {
        jdbc.update("""
                UPDATE mail_domain SET dkim_tokens = ?, dkim_status = ?, verified = ?, mail_from_status = ?,
                    last_checked_at = ? WHERE id = ?""",
                String.join(",", tokens), dkimStatus, verified, mailFromStatus, Timestamp.from(Instant.now()), id);
    }

    public void updateDefaultConfigSet(String id, String sesName) {
        jdbc.update("UPDATE mail_domain SET default_configuration_set = ? WHERE id = ?", sesName, id);
    }

    public void delete(String id) {
        jdbc.update("DELETE FROM mail_domain WHERE id = ?", id);
    }
}
