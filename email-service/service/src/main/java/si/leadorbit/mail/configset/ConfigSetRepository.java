package si.leadorbit.mail.configset;

import java.sql.ResultSet;
import java.sql.SQLException;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.List;
import java.util.Optional;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;

@Repository
public class ConfigSetRepository {

    private final JdbcTemplate jdbc;
    private final ObjectMapper json;

    public ConfigSetRepository(JdbcTemplate jdbc, ObjectMapper json) {
        this.jdbc = jdbc;
        this.json = json;
    }

    private ConfigSetRecord map(ResultSet rs, int i) throws SQLException {
        try {
            return new ConfigSetRecord(rs.getString("id"), rs.getString("organization_id"), rs.getString("name"),
                    ConfigSetSettings.Purpose.valueOf(rs.getString("purpose")), rs.getString("ses_name"),
                    rs.getString("arn"), json.readValue(rs.getString("settings"), ConfigSetSettings.class),
                    rs.getBoolean("events_enabled"), rs.getTimestamp("created_at").toInstant());
        } catch (JsonProcessingException e) {
            throw new SQLException("Bad settings JSON for configuration set " + rs.getString("id"), e);
        }
    }

    private String write(ConfigSetSettings s) {
        try {
            return json.writeValueAsString(s);
        } catch (JsonProcessingException e) {
            throw new IllegalStateException(e);
        }
    }

    public List<ConfigSetRecord> list(String organizationId) {
        return jdbc.query("SELECT * FROM mail_configuration_set WHERE organization_id = ? ORDER BY created_at",
                this::map, organizationId);
    }

    public Optional<ConfigSetRecord> find(String organizationId, String name) {
        return jdbc.query("SELECT * FROM mail_configuration_set WHERE organization_id = ? AND name = ?",
                this::map, organizationId, name).stream().findFirst();
    }

    public Optional<ConfigSetRecord> findBySesName(String organizationId, String sesName) {
        return jdbc.query("SELECT * FROM mail_configuration_set WHERE organization_id = ? AND ses_name = ?",
                this::map, organizationId, sesName).stream().findFirst();
    }

    public void insert(ConfigSetRecord r) {
        var now = Timestamp.from(Instant.now());
        jdbc.update("""
                INSERT INTO mail_configuration_set (id, organization_id, name, purpose, ses_name, arn, settings,
                    events_enabled, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                r.id(), r.organizationId(), r.name(), r.purpose().name(), r.sesName(), r.arn(), write(r.settings()),
                r.eventsEnabled(), now, now);
    }

    public void updateSettings(String id, ConfigSetSettings s) {
        jdbc.update("UPDATE mail_configuration_set SET settings = ?, updated_at = ? WHERE id = ?",
                write(s), Timestamp.from(Instant.now()), id);
    }

    public void markEventsEnabled(String id) {
        jdbc.update("UPDATE mail_configuration_set SET events_enabled = TRUE, updated_at = ? WHERE id = ?",
                Timestamp.from(Instant.now()), id);
    }

    public void delete(String id) {
        jdbc.update("DELETE FROM mail_configuration_set WHERE id = ?", id);
    }
}
