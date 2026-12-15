package si.leadorbit.mail.contract;

import static org.junit.jupiter.api.Assertions.*;

import java.io.ByteArrayInputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

import org.junit.jupiter.api.Test;

class RecipientFileTest {

    private static ByteArrayInputStream file(int lines) {
        var sb = new StringBuilder();
        for (int i = 0; i < lines; i++) {
            sb.append("{\"email\":\"user").append(i).append("@example.com\"}\n");
        }
        return new ByteArrayInputStream(sb.toString().getBytes(StandardCharsets.UTF_8));
    }

    @Test
    void parsesALineWithVariables() {
        var r = RecipientFile.parse("j", "o", 4,
                "{\"email\":\" Asha@Example.COM \",\"vars\":{\"first_name\":\"Asha\",\"orders\":3,\"x\":null}}");
        assertEquals("asha@example.com", r.email());
        assertEquals(4, r.seq());
        assertEquals(Map.of("first_name", "Asha", "orders", "3"), r.vars());
        assertEquals("j:4", r.key());
    }

    @Test
    void skipsBadLines() {
        assertNull(RecipientFile.parse("j", "o", 0, ""));
        assertNull(RecipientFile.parse("j", "o", 0, "not json"));
        assertNull(RecipientFile.parse("j", "o", 0, "[1,2]"));
        assertNull(RecipientFile.parse("j", "o", 0, "{\"email\":\"no-at-sign\"}"));
        assertNull(RecipientFile.parse("j", "o", 0, "{\"name\":\"no email\"}"));
        assertNull(RecipientFile.parse("j", "o", 0, "{\"email\":\"a@b.co\"}").vars());
    }

    @Test
    void splitsInBatchesAndKeepsLineNumbersAsSeq() throws Exception {
        var batches = new ArrayList<List<SendRecord>>();
        var lines = new ArrayList<Long>();
        var res = RecipientFile.split(file(25), "j", "o", 0, 10, (b, next) -> {
            batches.add(b);
            lines.add(next);
        }, () -> false);
        assertTrue(res.finished());
        assertEquals(25, res.records());
        assertEquals(25, res.nextLine());
        assertEquals(List.of(10L, 20L, 25L), lines);
        assertEquals(24, batches.get(2).get(4).seq());
    }

    @Test
    void stopsBetweenBatchesAndResumesFromTheLineReached() throws Exception {
        var seqs = new ArrayList<Integer>();
        var first = RecipientFile.split(file(25), "j", "o", 0, 10,
                (b, n) -> b.forEach(r -> seqs.add(r.seq())), () -> true);
        assertFalse(first.finished());
        assertEquals(10, first.nextLine());

        var rest = RecipientFile.split(file(25), "j", "o", first.nextLine(), 10,
                (b, n) -> b.forEach(r -> seqs.add(r.seq())), () -> false);
        assertTrue(rest.finished());
        assertEquals(15, rest.records());
        assertEquals(25, seqs.size());
        assertEquals(24, seqs.get(24));
    }

    @Test
    void continuationCarriesTheRunningTotal() {
        var r = SplitRequest.start("j", "o", "MARKETING", "b", "k").next(10, 9).next(20, 10);
        assertEquals(20, r.startLine());
        assertEquals(19, r.produced());
        assertEquals(2, r.chunk());
    }
}
