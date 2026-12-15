package si.leadorbit.mail.contract;

/**
 * What the Lambda tells the service about reading a file, on the Kafka job-events topic (key = jobId).
 * <ul>
 *   <li>SPLIT_PROGRESS: lines before {@code nextLine} are all on Kafka, {@code total} records so far (saved so a
 *       stalled job restarts there with the right count).</li>
 *   <li>SPLIT_DONE: the whole file is on Kafka; {@code total} is the number of lines that became records.</li>
 *   <li>SPLIT_FAILED: the file cannot be read (missing, not UTF-8 JSON lines...); {@code error} says why.</li>
 * </ul>
 */
public record JobEvent(Type type, String jobId, long nextLine, long total, String error) {

    public enum Type {
        SPLIT_PROGRESS, SPLIT_DONE, SPLIT_FAILED
    }

    /** {@code producedSoFar}: records produced for lines before {@code nextLine}, across all pieces. */
    public static JobEvent progress(String jobId, long nextLine, long producedSoFar) {
        return new JobEvent(Type.SPLIT_PROGRESS, jobId, nextLine, producedSoFar, null);
    }

    public static JobEvent done(String jobId, long lines, long total) {
        return new JobEvent(Type.SPLIT_DONE, jobId, lines, total, null);
    }

    public static JobEvent failed(String jobId, String error) {
        return new JobEvent(Type.SPLIT_FAILED, jobId, 0, 0, error);
    }
}
