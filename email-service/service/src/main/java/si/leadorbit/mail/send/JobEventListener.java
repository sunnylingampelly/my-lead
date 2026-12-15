package si.leadorbit.mail.send;

import java.util.List;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.stereotype.Component;

import si.leadorbit.mail.contract.JobEvent;
import si.leadorbit.mail.contract.Json;
import si.leadorbit.mail.contract.Topics;

/**
 * Applies the splitter Lambda's reports to the job: PENDING -> SPLITTING on the first progress, the total and
 * SENDING when the file is done, FAILED when it cannot be read. A paused or cancelled job keeps its status but
 * still learns its total (resume needs it to know when the job is complete).
 */
@Component
public class JobEventListener {

    private static final Logger log = LoggerFactory.getLogger(JobEventListener.class);
    private static final List<JobRecord.Status> READING = List.of(JobRecord.Status.PENDING, JobRecord.Status.SPLITTING);

    private final JobRepository jobs;
    private final SendContext context;

    public JobEventListener(JobRepository jobs, SendContext context) {
        this.jobs = jobs;
        this.context = context;
    }

    @KafkaListener(topics = Topics.JOB_EVENTS, containerFactory = "eventsListenerFactory", groupId = "mail-job-events")
    public void onEvent(String value) {
        JobEvent e;
        try {
            e = Json.read(value, JobEvent.class);
        } catch (IllegalArgumentException ex) {
            log.warn("Dropping unreadable job event: {}", ex.getMessage());
            return;
        }
        handle(e);
    }

    public void handle(JobEvent e) {
        if (jobs.find(e.jobId()).isEmpty()) {
            return;
        }
        switch (e.type()) {
            case SPLIT_PROGRESS -> {
                jobs.saveSplitProgress(e.jobId(), e.nextLine(), e.total());
                jobs.transition(e.jobId(), List.of(JobRecord.Status.PENDING), JobRecord.Status.SPLITTING, null);
            }
            case SPLIT_DONE -> {
                if (e.total() == 0) {
                    jobs.transition(e.jobId(), READING, JobRecord.Status.FAILED,
                            "The recipient file has no valid email addresses");
                } else {
                    jobs.saveSplitProgress(e.jobId(), e.nextLine(), e.total());
                    jobs.setTotal(e.jobId(), (int) e.total());
                    jobs.transition(e.jobId(), READING, JobRecord.Status.SENDING, null);
                    log.info("Job {}: {} emails on Kafka", e.jobId(), e.total());
                }
            }
            case SPLIT_FAILED -> {
                jobs.transition(e.jobId(), READING, JobRecord.Status.FAILED, e.error());
                log.warn("Job {} failed: {}", e.jobId(), e.error());
            }
        }
        context.forgetJob(e.jobId());
    }
}
