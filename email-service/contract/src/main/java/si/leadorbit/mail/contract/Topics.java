package si.leadorbit.mail.contract;

/** Kafka topic names shared by the service and the Lambda. */
public final class Topics {

    public static final String SEND = "mail.send";
    public static final String SEND_TRANSACTIONAL = "mail.send.transactional";
    public static final String JOB_EVENTS = "mail.job-events";
    public static final String DEAD_LETTER = "mail.send.dlt";

    private Topics() {
    }

    public static String send(String stream) {
        return "TRANSACTIONAL".equals(stream) ? SEND_TRANSACTIONAL : SEND;
    }
}
