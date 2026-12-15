package si.leadorbit.mail.send;

import java.sql.Timestamp;
import java.time.Duration;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.UUID;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

import si.leadorbit.mail.contract.Json;
import si.leadorbit.mail.contract.SendRecord;

/**
 * mail_message rows. Statuses: QUEUED (waiting: job paused, or handed back), SENDING (claimed by a sender),
 * SENT, RETRYING (waiting in SQS), FAILED, SKIPPED (cancelled job, or an address already earlier in the file),
 * UNKNOWN (a sender died mid-call; never resent, since SES may have sent it).
 *
 * <p>Rows are created by the senders from the Kafka records the Lambda wrote, not in advance: the Lambda never
 * touches the database.
 */
@Repository
public class MessageRepository {

    public record Claimed(String jobId, int seq, String email, String varsJson, int attempts) {
    }

    public record Outcome(String jobId, int seq, String status, String sesMessageId, String error) {
    }

    private final JdbcTemplate jdbc;

    public MessageRepository(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    private static String vars(SendRecord r) {
        return r.vars() == null || r.vars().isEmpty() ? null : Json.write(r.vars());
    }

    /**
     * Create rows for records seen for the first time, with {@code status}. A line whose address appeared earlier
     * in the job gets a SKIPPED row instead. Records whose row already exists are left alone.
     */
    private void insertNew(String jobId, String organizationId, List<SendRecord> recs, String status, String token) {
        var fresh = recs.stream().filter(r -> r.email() != null).toList();
        if (fresh.isEmpty()) {
            return;
        }
        var now = Timestamp.from(Instant.now());
        boolean claiming = "SENDING".equals(status);
        jdbc.batchUpdate("""
                INSERT IGNORE INTO mail_message (job_id, seq, organization_id, email, email_key, vars, status, attempts,
                    claim_token, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                fresh, 1000, (ps, r) -> {
                    ps.setString(1, jobId);
                    ps.setInt(2, r.seq());
                    ps.setString(3, organizationId);
                    ps.setString(4, r.email());
                    ps.setString(5, r.email());
                    ps.setString(6, vars(r));
                    ps.setString(7, status);
                    ps.setInt(8, claiming ? 1 : 0);
                    ps.setString(9, claiming ? token : null);
                    ps.setTimestamp(10, now);
                });
        // Lines still without a row lost on the address: same address earlier in the file.
        jdbc.batchUpdate("""
                INSERT IGNORE INTO mail_message (job_id, seq, organization_id, email, email_key, vars, status, attempts,
                    last_error, updated_at)
                VALUES (?, ?, ?, ?, NULL, NULL, 'SKIPPED', 0, 'Same address earlier in this send', ?)""",
                fresh, 1000, (ps, r) -> {
                    ps.setString(1, jobId);
                    ps.setInt(2, r.seq());
                    ps.setString(3, organizationId);
                    ps.setString(4, r.email());
                    ps.setTimestamp(5, now);
                });
    }

    /**
     * Take the given emails of one job for sending: new ones are inserted already claimed, existing ones waiting
     * (QUEUED, RETRYING) are claimed with one UPDATE. Only one sender can win a row, so a Kafka record delivered
     * twice, or a retry racing a resume, never sends the email twice.
     */
    public List<Claimed> claim(String jobId, String organizationId, List<SendRecord> recs) {
        if (recs.isEmpty()) {
            return List.of();
        }
        String token = UUID.randomUUID().toString();
        insertNew(jobId, organizationId, recs, "SENDING", token);
        String in = String.join(",", Collections.nCopies(recs.size(), "?"));
        var args = new ArrayList<Object>(List.of(token, Timestamp.from(Instant.now()), jobId));
        recs.forEach(r -> args.add(r.seq()));
        jdbc.update("UPDATE mail_message SET status = 'SENDING', claim_token = ?, attempts = attempts + 1, updated_at = ?"
                + " WHERE job_id = ? AND status IN ('QUEUED', 'RETRYING') AND seq IN (" + in + ")", args.toArray());
        return jdbc.query("SELECT job_id, seq, email, vars, attempts FROM mail_message WHERE claim_token = ?",
                (rs, i) -> new Claimed(rs.getString("job_id"), rs.getInt("seq"), rs.getString("email"),
                        rs.getString("vars"), rs.getInt("attempts")), token);
    }

    /** Record emails without sending them: QUEUED for a paused job (resume sends them), SKIPPED for a cancelled one. */
    public void park(String jobId, String organizationId, List<SendRecord> recs, String status) {
        insertNew(jobId, organizationId, recs, status, null);
    }

    /** Settle claimed messages: SENT, FAILED, RETRYING or QUEUED (handed back without counting an attempt). */
    public void settle(List<Outcome> outcomes) {
        var now = Timestamp.from(Instant.now());
        jdbc.batchUpdate("""
                UPDATE mail_message SET status = ?, ses_message_id = COALESCE(?, ses_message_id), last_error = ?,
                    attempts = CASE WHEN ? = 'QUEUED' THEN GREATEST(attempts - 1, 0) ELSE attempts END,
                    claim_token = NULL, updated_at = ?
                WHERE job_id = ? AND seq = ? AND status = 'SENDING'""",
                outcomes, 500, (ps, o) -> {
                    ps.setString(1, o.status());
                    ps.setString(2, o.sesMessageId());
                    ps.setString(3, o.error() == null ? null : o.error().substring(0, Math.min(500, o.error().length())));
                    ps.setString(4, o.status());
                    ps.setTimestamp(5, now);
                    ps.setString(6, o.jobId());
                    ps.setInt(7, o.seq());
                });
    }

    public int skipRemaining(String jobId, String reason) {
        return jdbc.update("UPDATE mail_message SET status = 'SKIPPED', last_error = ?, updated_at = ?"
                + " WHERE job_id = ? AND status IN ('QUEUED', 'RETRYING')", reason, Timestamp.from(Instant.now()), jobId);
    }

    /** Waiting messages (QUEUED or RETRYING) after {@code afterSeq}, in order, for re-queueing a resumed job. */
    public List<SendRecord> waiting(String jobId, int afterSeq, int limit) {
        return jdbc.query("SELECT organization_id, seq, email FROM mail_message WHERE job_id = ?"
                        + " AND status IN ('QUEUED', 'RETRYING') AND seq > ? ORDER BY seq LIMIT ?",
                (rs, i) -> new SendRecord(jobId, rs.getString("organization_id"), rs.getInt("seq"), null, null),
                jobId, afterSeq, limit);
    }

    public record Key(String jobId, int seq) {
    }

    /**
     * RETRYING rows untouched for longer than the longest backoff: their retry was lost. Their updated_at is
     * bumped so the next sweep does not pick them again while the new attempt is under way.
     */
    public List<Key> takeLostRetries(Duration olderThan, int limit) {
        var cutoff = Timestamp.from(Instant.now().minus(olderThan));
        var keys = jdbc.query("SELECT job_id, seq FROM mail_message WHERE status = 'RETRYING' AND updated_at < ? LIMIT ?",
                (rs, i) -> new Key(rs.getString("job_id"), rs.getInt("seq")), cutoff, limit);
        var now = Timestamp.from(Instant.now());
        jdbc.batchUpdate("UPDATE mail_message SET updated_at = ? WHERE job_id = ? AND seq = ? AND status = 'RETRYING'",
                keys, 500, (ps, k) -> {
                    ps.setTimestamp(1, now);
                    ps.setString(2, k.jobId());
                    ps.setInt(3, k.seq());
                });
        return keys;
    }

    public long openCount(String jobId) {
        Long n = jdbc.queryForObject("SELECT COUNT(*) FROM mail_message WHERE job_id = ?"
                + " AND status IN ('QUEUED', 'SENDING', 'RETRYING')", Long.class, jobId);
        return n == null ? 0 : n;
    }

    public int count(String jobId) {
        Integer n = jdbc.queryForObject("SELECT COUNT(*) FROM mail_message WHERE job_id = ?", Integer.class, jobId);
        return n == null ? 0 : n;
    }

    /** Claimed long ago and never settled: the sender died during the SES call. */
    public int markStaleUnknown(Duration olderThan) {
        return jdbc.update("UPDATE mail_message SET status = 'UNKNOWN', claim_token = NULL,"
                        + " last_error = 'Sender stopped during the SES call; not resent' WHERE status = 'SENDING' AND updated_at < ?",
                Timestamp.from(Instant.now().minus(olderThan)));
    }
}
