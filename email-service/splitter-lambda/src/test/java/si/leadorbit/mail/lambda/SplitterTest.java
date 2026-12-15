package si.leadorbit.mail.lambda;

import static org.junit.jupiter.api.Assertions.*;

import java.io.ByteArrayInputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.atomic.AtomicInteger;

import org.apache.kafka.clients.producer.MockProducer;
import org.apache.kafka.common.serialization.StringSerializer;
import org.junit.jupiter.api.Test;

import si.leadorbit.mail.contract.JobEvent;
import si.leadorbit.mail.contract.Json;
import si.leadorbit.mail.contract.SendRecord;
import si.leadorbit.mail.contract.SplitRequest;
import si.leadorbit.mail.contract.Topics;

class SplitterTest {

    private static ByteArrayInputStream file(int lines) {
        var sb = new StringBuilder();
        for (int i = 0; i < lines; i++) {
            sb.append(i == 3 ? "garbage" : "{\"email\":\"u" + i + "@example.com\",\"vars\":{\"n\":" + i + "}}").append('\n');
        }
        return new ByteArrayInputStream(sb.toString().getBytes(StandardCharsets.UTF_8));
    }

    private static MockProducer<String, String> producer() {
        return new MockProducer<>(true, null, new StringSerializer(), new StringSerializer());
    }

    private static List<JobEvent> events(MockProducer<String, String> p) {
        return p.history().stream().filter(r -> r.topic().equals(Topics.JOB_EVENTS))
                .map(r -> Json.read(r.value(), JobEvent.class)).toList();
    }

    @Test
    void wholeFileInOnePiece() throws Exception {
        var kafka = producer();
        var continued = new ArrayList<SplitRequest>();
        var s = new Splitter(r -> file(25), kafka, continued::add, 10);
        var res = s.run(SplitRequest.start("job1", "org1", "MARKETING", "b", "k"), () -> false);

        assertTrue(res.finished());
        assertTrue(continued.isEmpty());
        var sends = kafka.history().stream().filter(r -> r.topic().equals(Topics.SEND)).toList();
        assertEquals(24, sends.size()); // line 3 is garbage
        var first = Json.read(sends.get(0).value(), SendRecord.class);
        assertEquals("job1:0", sends.get(0).key());
        assertEquals("u0@example.com", first.email());
        assertEquals("0", first.vars().get("n"));

        var ev = events(kafka);
        assertEquals(JobEvent.Type.SPLIT_DONE, ev.get(ev.size() - 1).type());
        assertEquals(24, ev.get(ev.size() - 1).total());
        assertEquals(25, ev.get(ev.size() - 1).nextLine());
    }

    @Test
    void transactionalGoesToItsOwnTopic() throws Exception {
        var kafka = producer();
        new Splitter(r -> file(2), kafka, r -> { }, 10)
                .run(SplitRequest.start("j", "o", "TRANSACTIONAL", "b", "k"), () -> false);
        assertTrue(kafka.history().stream().anyMatch(r -> r.topic().equals(Topics.SEND_TRANSACTIONAL)));
        assertTrue(kafka.history().stream().noneMatch(r -> r.topic().equals(Topics.SEND)));
    }

    @Test
    void handsOverToAContinuationWhenTimeIsShortAndTheChainAddsUp() throws Exception {
        var kafka = producer();
        var queue = new ArrayList<SplitRequest>();
        var calls = new AtomicInteger();
        var s = new Splitter(r -> file(25), kafka, queue::add, 10);

        // first piece: time runs out after its first batch
        var res1 = s.run(SplitRequest.start("j", "o", "MARKETING", "b", "k"), () -> calls.incrementAndGet() >= 1);
        assertFalse(res1.finished());
        assertEquals(1, queue.size());
        // a batch is 10 records; line 3 is garbage, so the first piece reads 11 lines
        assertEquals(11, queue.get(0).startLine());
        assertEquals(10, queue.get(0).produced());

        // the continuation finishes the file
        var res2 = s.run(queue.get(0), () -> false);
        assertTrue(res2.finished());
        var done = events(kafka).stream().filter(e -> e.type() == JobEvent.Type.SPLIT_DONE).findFirst().orElseThrow();
        assertEquals(24, done.total());
        long distinct = kafka.history().stream().filter(r -> r.topic().equals(Topics.SEND)).map(r -> r.key())
                .distinct().count();
        assertEquals(24, distinct);
    }

    @Test
    void kafkaRefusalFailsThePieceSoSqsRetriesIt() {
        var kafka = new MockProducer<String, String>(true, null, new StringSerializer(), new StringSerializer()) {
            @Override
            public synchronized java.util.concurrent.Future<org.apache.kafka.clients.producer.RecordMetadata> send(
                    org.apache.kafka.clients.producer.ProducerRecord<String, String> record) {
                return java.util.concurrent.CompletableFuture.failedFuture(new RuntimeException("broker down"));
            }
        };
        var queue = new ArrayList<SplitRequest>();
        var s = new Splitter(r -> file(5), kafka, queue::add, 10);
        assertThrows(java.util.concurrent.ExecutionException.class,
                () -> s.run(SplitRequest.start("j", "o", "MARKETING", "b", "k"), () -> false));
        assertTrue(queue.isEmpty());
    }

    @Test
    void failureEventForAnUnreadableFile() {
        var kafka = producer();
        new Splitter(r -> file(1), kafka, r -> { }, 10).fail(SplitRequest.start("j", "o", "MARKETING", "b", "k"), "missing");
        assertEquals(JobEvent.Type.SPLIT_FAILED, events(kafka).get(0).type());
        assertEquals("missing", events(kafka).get(0).error());
    }
}
