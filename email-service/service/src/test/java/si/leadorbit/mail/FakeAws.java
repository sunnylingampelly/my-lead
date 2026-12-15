package si.leadorbit.mail;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.UncheckedIOException;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CopyOnWriteArrayList;

import software.amazon.awssdk.core.ResponseInputStream;
import software.amazon.awssdk.core.sync.RequestBody;
import software.amazon.awssdk.http.AbortableInputStream;
import software.amazon.awssdk.services.s3.S3Client;
import software.amazon.awssdk.services.s3.model.GetObjectRequest;
import software.amazon.awssdk.services.s3.model.GetObjectResponse;
import software.amazon.awssdk.services.s3.model.NoSuchKeyException;
import software.amazon.awssdk.services.s3.model.PutObjectRequest;
import software.amazon.awssdk.services.s3.model.PutObjectResponse;
import software.amazon.awssdk.services.sqs.SqsClient;
import software.amazon.awssdk.services.sqs.model.SendMessageRequest;
import software.amazon.awssdk.services.sqs.model.SendMessageResponse;

/** In-memory S3 and SQS for tests (the SDK's own interfaces, so the service code runs unchanged). */
final class FakeAws {

    private FakeAws() {
    }

    static final class S3 implements S3Client {
        final Map<String, byte[]> objects = new ConcurrentHashMap<>();

        @Override
        public PutObjectResponse putObject(PutObjectRequest r, RequestBody body) {
            try (var in = body.contentStreamProvider().newStream()) {
                objects.put(r.bucket() + "/" + r.key(), in.readAllBytes());
            } catch (IOException e) {
                throw new UncheckedIOException(e);
            }
            return PutObjectResponse.builder().build();
        }

        @Override
        public ResponseInputStream<GetObjectResponse> getObject(GetObjectRequest r) {
            byte[] data = objects.get(r.bucket() + "/" + r.key());
            if (data == null) {
                throw NoSuchKeyException.builder().message("no such key").build();
            }
            return new ResponseInputStream<>(GetObjectResponse.builder().build(),
                    AbortableInputStream.create(new ByteArrayInputStream(data)));
        }

        @Override
        public String serviceName() {
            return "s3-fake";
        }

        @Override
        public void close() {
        }
    }

    static final class Sqs implements SqsClient {
        final List<SendMessageRequest> sent = new CopyOnWriteArrayList<>();

        @Override
        public SendMessageResponse sendMessage(SendMessageRequest r) {
            sent.add(r);
            return SendMessageResponse.builder().messageId("m" + sent.size()).build();
        }

        @Override
        public String serviceName() {
            return "sqs-fake";
        }

        @Override
        public void close() {
        }
    }
}
