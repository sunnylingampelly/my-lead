package si.leadorbit.mail.contract;

/**
 * The SQS message that starts (or continues) reading a job's recipient file. The service sends the first one
 * with {@code startLine = 0}; a Lambda that runs short of time sends the next one itself with the line it
 * reached, so a file of any size is read in 15-minute pieces.
 *
 * @param stream   MARKETING or TRANSACTIONAL: picks the Kafka topic
 * @param produced records produced by earlier pieces, so the last piece can report the job's total
 * @param chunk    0 for the service's message, then 1, 2, ... for each continuation (for logs and alarms)
 */
public record SplitRequest(String jobId, String organizationId, String stream, String bucket, String key,
                           long startLine, long produced, int chunk) {

    public static SplitRequest start(String jobId, String organizationId, String stream, String bucket, String key) {
        return new SplitRequest(jobId, organizationId, stream, bucket, key, 0, 0, 0);
    }

    public SplitRequest next(long line, long producedNow) {
        return new SplitRequest(jobId, organizationId, stream, bucket, key, line, produced + producedNow, chunk + 1);
    }
}
