package si.leadorbit.mail.lambda;

import java.io.InputStream;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.Future;
import java.util.function.BooleanSupplier;
import java.util.function.Consumer;
import java.util.function.Function;

import org.apache.kafka.clients.producer.Producer;
import org.apache.kafka.clients.producer.ProducerRecord;
import org.apache.kafka.clients.producer.RecordMetadata;

import si.leadorbit.mail.contract.JobEvent;
import si.leadorbit.mail.contract.Json;
import si.leadorbit.mail.contract.RecipientFile;
import si.leadorbit.mail.contract.SplitRequest;
import si.leadorbit.mail.contract.Topics;

/**
 * Reads one piece of a recipient file onto Kafka. Each batch is flushed and confirmed by Kafka (acks=all) before
 * a SPLIT_PROGRESS event says those lines are done. When time runs short, the next piece is handed to SQS and
 * this one stops; at the end of the file a SPLIT_DONE event carries the job's total.
 *
 * <p>A piece that dies part way is retried by SQS from its own start line. Lines produced twice are harmless:
 * the senders insert each (job, line) once.
 */
public class Splitter {

    private final Function<SplitRequest, InputStream> open;
    private final Producer<String, String> kafka;
    private final Consumer<SplitRequest> continueWith;
    private final int batchSize;

    public Splitter(Function<SplitRequest, InputStream> open, Producer<String, String> kafka,
                    Consumer<SplitRequest> continueWith, int batchSize) {
        this.open = open;
        this.kafka = kafka;
        this.continueWith = continueWith;
        this.batchSize = batchSize;
    }

    /** @return the result of this piece; {@code finished} false means a continuation was queued. */
    public RecipientFile.Result run(SplitRequest req, BooleanSupplier timeIsShort) throws Exception {
        String topic = Topics.send(req.stream());
        long[] producedSoFar = {req.produced()};
        RecipientFile.Result res;
        try (InputStream in = open.apply(req)) {
            res = RecipientFile.split(in, req.jobId(), req.organizationId(), req.startLine(), batchSize,
                    (batch, nextLine) -> {
                        var sent = new ArrayList<Future<RecordMetadata>>(batch.size());
                        for (var r : batch) {
                            sent.add(kafka.send(new ProducerRecord<>(topic, r.key(), Json.write(r))));
                        }
                        kafka.flush();
                        for (var f : sent) {
                            f.get(); // throws if Kafka refused any record: SQS retries this piece
                        }
                        producedSoFar[0] += batch.size();
                        event(JobEvent.progress(req.jobId(), nextLine, producedSoFar[0]));
                    }, timeIsShort);
        }
        if (res.finished()) {
            event(JobEvent.done(req.jobId(), res.nextLine(), req.produced() + res.records()));
            kafka.flush();
        } else {
            kafka.flush();
            continueWith.accept(req.next(res.nextLine(), res.records()));
        }
        return res;
    }

    public void fail(SplitRequest req, String error) {
        event(JobEvent.failed(req.jobId(), error));
        kafka.flush();
    }

    private void event(JobEvent e) {
        kafka.send(new ProducerRecord<>(Topics.JOB_EVENTS, e.jobId(), Json.write(e)));
    }

    static List<String> describe(RecipientFile.Result r) {
        return List.of("nextLine=" + r.nextLine(), "records=" + r.records(), "finished=" + r.finished());
    }
}
