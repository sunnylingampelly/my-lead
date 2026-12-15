package si.leadorbit.mail.send;

import java.sql.ResultSet;
import java.sql.SQLException;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;

@Repository
public class JobRepository {

    private static final TypeReference<Map<String, String>> TAGS = new TypeReference<>() {
    };

    private final JdbcTemplate jdbc;
    private final ObjectMapper json;

    public JobRepository(JdbcTemplate jdbc, ObjectMapper json) {
        this.jdbc = jdbc;
        this.json = json;
    }

    private JobRecord map(ResultSet rs, int i) throws SQLException {
        Map<String, String> tags;
        try {
            String t = rs.getString("tags");
            tags = t == null ? Map.of() : json.readValue(t, TAGS);
        } catch (JsonProcessingException e) {
            throw new SQLException("Bad tags JSON on job " + rs.getString("id"), e);
        }
        Timestamp fin = rs.getTimestamp("finished_at");
        return new JobRecord(rs.getString("id"), rs.getString("organization_id"), rs.getString("idempotency_key"),
                rs.getString("external_ref"), JobRecord.Stream.valueOf(rs.getString("stream")),
                rs.getString("configuration_set"), rs.getString("from_address"), rs.getString("from_name"),
                rs.getString("reply_to"), rs.getString("subject"), rs.getString("html"), rs.getString("text_body"),
                tags, rs.getString("recipients_s3_key"), JobRecord.Status.valueOf(rs.getString("status")),
                rs.getInt("total"), rs.getLong("split_offset"), rs.getLong("split_produced"), rs.getString("error"),
                rs.getTimestamp("created_at").toInstant(), fin == null ? null : fin.toInstant());
    }

    public Optional<JobRecord> find(String id) {
        return jdbc.query("SELECT * FROM mail_job WHERE id = ?", this::map, id).stream().findFirst();
    }

    public Optional<JobRecord> find(String organizationId, String id) {
        return jdbc.query("SELECT * FROM mail_job WHERE organization_id = ? AND id = ?", this::map, organizationId, id)
                .stream().findFirst();
    }

    public Optional<JobRecord> findByIdempotencyKey(String organizationId, String key) {
        return jdbc.query("SELECT * FROM mail_job WHERE organization_id = ? AND idempotency_key = ?", this::map,
                organizationId, key).stream().findFirst();
    }

    public List<JobRecord> list(String organizationId, int limit) {
        return jdbc.query("SELECT * FROM mail_job WHERE organization_id = ? ORDER BY created_at DESC LIMIT ?",
                this::map, organizationId, limit);
    }

    public List<String> idsWithStatus(JobRecord.Status status, int limit) {
        return jdbc.queryForList("SELECT id FROM mail_job WHERE status = ? ORDER BY created_at LIMIT ?", String.class,
                status.name(), limit);
    }

    public void insert(JobRecord j) {
        var now = Timestamp.from(Instant.now());
        try {
            jdbc.update("""
                    INSERT INTO mail_job (id, organization_id, idempotency_key, external_ref, stream, configuration_set,
                        from_address, from_name, reply_to, subject, html, text_body, tags, recipients_s3_key, status,
                        total, split_offset, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)""",
                    j.id(), j.organizationId(), j.idempotencyKey(), j.externalRef(), j.stream().name(),
                    j.configurationSet(), j.fromAddress(), j.fromName(), j.replyTo(), j.subject(), j.html(),
                    j.textBody(), json.writeValueAsString(j.tags()), j.recipientsS3Key(), j.status().name(),
                    j.total(), now, now);
        } catch (JsonProcessingException e) {
            throw new IllegalStateException(e);
        }
    }

    /** Move from one of {@code from} to {@code to}; false when the job was in some other state. */
    public boolean transition(String id, List<JobRecord.Status> from, JobRecord.Status to, String error) {
        String in = String.join(",", from.stream().map(s -> "'" + s.name() + "'").toList());
        boolean finished = to == JobRecord.Status.COMPLETED || to == JobRecord.Status.CANCELLED
                || to == JobRecord.Status.FAILED;
        return jdbc.update("UPDATE mail_job SET status = ?, error = COALESCE(?, error), updated_at = ?, finished_at = "
                        + (finished ? "?" : "finished_at") + " WHERE id = ? AND status IN (" + in + ")",
                finished
                        ? new Object[]{to.name(), error, Timestamp.from(Instant.now()), Timestamp.from(Instant.now()), id}
                        : new Object[]{to.name(), error, Timestamp.from(Instant.now()), id}) == 1;
    }

    /** PENDING or SPLITTING jobs with no progress for a while: their splitter died or the record was lost. */
    public List<String> stalledSplits(java.time.Duration olderThan) {
        return jdbc.queryForList("SELECT id FROM mail_job WHERE status IN ('PENDING', 'SPLITTING') AND updated_at < ?",
                String.class, Timestamp.from(Instant.now().minus(olderThan)));
    }

    public void touch(String id) {
        jdbc.update("UPDATE mail_job SET updated_at = ? WHERE id = ?", Timestamp.from(Instant.now()), id);
    }

    /** Only ever moves forward (a duplicate Lambda chain may report an older line). */
    public void saveSplitProgress(String id, long nextLine, long produced) {
        jdbc.update("""
                UPDATE mail_job SET split_produced = IF(? > split_offset, ?, split_produced),
                    split_offset = GREATEST(split_offset, ?), updated_at = ? WHERE id = ?""",
                nextLine, produced, nextLine, Timestamp.from(Instant.now()), id);
    }

    public void setTotal(String id, int total) {
        jdbc.update("UPDATE mail_job SET total = ?, updated_at = ? WHERE id = ?", total, Timestamp.from(Instant.now()), id);
    }

    /** Emails per status, e.g. {QUEUED: 10, SENT: 990}. */
    public Map<String, Long> counts(String jobId) {
        var out = new LinkedHashMap<String, Long>();
        jdbc.query("SELECT status, COUNT(*) n FROM mail_message WHERE job_id = ? GROUP BY status",
                rs -> {
                    out.put(rs.getString("status"), rs.getLong("n"));
                }, jobId);
        return out;
    }
}
