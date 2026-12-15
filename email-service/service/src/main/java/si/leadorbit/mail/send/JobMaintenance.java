package si.leadorbit.mail.send;

import java.time.Duration;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

import si.leadorbit.mail.contract.SendRecord;

/**
 * Housekeeping every 30 seconds (safe to run on every instance at once):
 * <ul>
 *   <li>a SENDING job is COMPLETED once every line has its row ({@code total}) and none is still open;</li>
 *   <li>a row claimed more than 10 minutes ago and never settled becomes UNKNOWN (the sender died during the
 *       SES call; resending could deliver twice, so it is not resent);</li>
 *   <li>a row RETRYING for over 20 minutes (longer than the longest backoff) lost its retry and is re-queued;</li>
 *   <li>a job still PENDING or SPLITTING with no word from the Lambda for 16 minutes (a Lambda runs at most
 *       15) gets its SQS event again, from the last line reported.</li>
 * </ul>
 */
@Component
public class JobMaintenance {

    private static final Logger log = LoggerFactory.getLogger(JobMaintenance.class);

    private final JobRepository jobs;
    private final MessageRepository messages;
    private final SendContext context;
    private final SendTopics topics;
    private final JobDispatcher dispatcher;

    public JobMaintenance(JobRepository jobs, MessageRepository messages, SendContext context, SendTopics topics,
                          JobDispatcher dispatcher) {
        this.jobs = jobs;
        this.messages = messages;
        this.context = context;
        this.topics = topics;
        this.dispatcher = dispatcher;
    }

    @Scheduled(fixedDelayString = "PT30S", initialDelayString = "PT30S")
    public void run() {
        try {
            completeFinished();
            int unknown = messages.markStaleUnknown(Duration.ofMinutes(10));
            if (unknown > 0) {
                log.warn("{} emails marked UNKNOWN (sender stopped during the SES call)", unknown);
            }
            requeueLostRetries();
            restartStalledSplits();
        } catch (RuntimeException e) {
            log.warn("Maintenance pass failed: {}", e.toString());
        }
    }

    private void completeFinished() {
        for (String id : jobs.idsWithStatus(JobRecord.Status.SENDING, 500)) {
            var job = jobs.find(id).orElse(null);
            if (job == null || job.total() == 0) {
                continue;
            }
            if (messages.count(id) >= job.total() && messages.openCount(id) == 0
                    && jobs.transition(id, List.of(JobRecord.Status.SENDING), JobRecord.Status.COMPLETED, null)) {
                context.forgetJob(id);
                log.info("Job {} completed", id);
            }
        }
    }

    private void requeueLostRetries() {
        var lost = messages.takeLostRetries(Duration.ofMinutes(20), 5000);
        if (lost.isEmpty()) {
            return;
        }
        Map<String, List<Integer>> byJob = new LinkedHashMap<>();
        lost.forEach(k -> byJob.computeIfAbsent(k.jobId(), x -> new ArrayList<>()).add(k.seq()));
        byJob.forEach((jobId, seqs) -> context.job(jobId).ifPresent(j -> topics.publish(j.stream(),
                seqs.stream().map(s -> new SendRecord(jobId, j.organizationId(), s, null, null)).toList())));
        log.info("Re-queued {} retries that were lost", lost.size());
    }

    private void restartStalledSplits() {
        for (String id : jobs.stalledSplits(Duration.ofMinutes(16))) {
            var job = jobs.find(id).orElse(null);
            if (job == null) {
                continue;
            }
            jobs.touch(id);
            try {
                dispatcher.dispatch(job);
                log.info("Job {}: no word from the splitter, sent its event again from line {}", id, job.splitOffset());
            } catch (RuntimeException e) {
                log.warn("Job {}: could not send its event again: {}", id, e.getMessage());
            }
        }
    }
}
