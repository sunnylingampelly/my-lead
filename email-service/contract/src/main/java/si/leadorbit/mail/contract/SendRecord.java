package si.leadorbit.mail.contract;

import java.util.Map;

/**
 * One email on a Kafka send topic (key {@code jobId:seq}). The Lambda writes these from the recipient file; the
 * service writes them again for retries and resumed jobs. {@code seq} is the line number in the file, so the
 * same line always has the same identity however many times it is produced.
 *
 * @param email null only on records re-published for a row the database already has
 */
public record SendRecord(String jobId, String organizationId, int seq, String email, Map<String, String> vars) {

    public String key() {
        return jobId + ":" + seq;
    }
}
