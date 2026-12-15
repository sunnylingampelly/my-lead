package si.leadorbit.mail.contract;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.function.BooleanSupplier;
import java.util.regex.Pattern;

import com.fasterxml.jackson.databind.JsonNode;

/**
 * Reads a recipient file: one JSON object per line, {@code {"email": "a@b.com", "vars": {"first_name": "Asha"}}}.
 * Blank lines, bad JSON and bad addresses are skipped, never fatal. Used by the Lambda, and by the service
 * itself in development when there is no Lambda.
 */
public final class RecipientFile {

    public static final Pattern EMAIL =
            Pattern.compile("^[^@\\s\"<>,;]{1,64}@([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\\.)+[a-z]{2,63}$");

    /** Receives each batch; must not return until the batch is safely on Kafka. */
    public interface Sink {
        void accept(List<SendRecord> batch, long nextLine) throws Exception;
    }

    /**
     * @param nextLine the line to start from next time (equal to lines read so far)
     * @param records  records produced in this run
     * @param finished true when the end of the file was reached, false when {@code stop} cut the run short
     */
    public record Result(long nextLine, long records, boolean finished) {
    }

    private RecipientFile() {
    }

    public static boolean validEmail(String email) {
        return email != null && email.length() <= 320 && EMAIL.matcher(email).matches();
    }

    public static String normalize(String email) {
        return email == null ? null : email.trim().toLowerCase(Locale.ROOT);
    }

    /** One line -> a record, or null when the line is skipped. */
    public static SendRecord parse(String jobId, String organizationId, int seq, String line) {
        if (line == null || line.isBlank()) {
            return null;
        }
        try {
            JsonNode n = Json.MAPPER.readTree(line);
            if (n == null || !n.isObject()) {
                return null;
            }
            String email = normalize(n.path("email").asText(""));
            if (!validEmail(email)) {
                return null;
            }
            Map<String, String> vars = null;
            JsonNode v = n.get("vars");
            if (v != null && v.isObject() && !v.isEmpty()) {
                vars = new LinkedHashMap<>();
                for (var f : v.properties()) {
                    if (!f.getValue().isNull()) {
                        vars.put(f.getKey(), f.getValue().isValueNode() ? f.getValue().asText() : f.getValue().toString());
                    }
                }
            }
            return new SendRecord(jobId, organizationId, seq, email, vars);
        } catch (IOException e) {
            return null;
        }
    }

    /**
     * Read from {@code startLine}, handing batches to the sink. Checks {@code stop} between batches (the Lambda
     * stops when its time is nearly up) and returns where it got to.
     */
    public static Result split(InputStream in, String jobId, String organizationId, long startLine, int batchSize,
                               Sink sink, BooleanSupplier stop) throws Exception {
        long line = 0;
        long produced = 0;
        var batch = new ArrayList<SendRecord>(batchSize);
        try (var reader = new BufferedReader(new InputStreamReader(in, StandardCharsets.UTF_8), 1 << 16)) {
            String text;
            while ((text = reader.readLine()) != null) {
                long seq = line++;
                if (seq < startLine) {
                    continue;
                }
                if (seq >= Integer.MAX_VALUE) {
                    throw new IllegalArgumentException("The recipient file has too many lines");
                }
                var rec = parse(jobId, organizationId, (int) seq, text);
                if (rec != null) {
                    batch.add(rec);
                }
                if (batch.size() >= batchSize) {
                    sink.accept(List.copyOf(batch), line);
                    produced += batch.size();
                    batch.clear();
                    if (stop.getAsBoolean()) {
                        return new Result(line, produced, false);
                    }
                }
            }
        }
        sink.accept(List.copyOf(batch), line);
        produced += batch.size();
        return new Result(line, produced, true);
    }
}
