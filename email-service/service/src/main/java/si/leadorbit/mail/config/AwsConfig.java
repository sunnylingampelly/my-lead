package si.leadorbit.mail.config;

import java.net.URI;
import java.time.Duration;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.util.StringUtils;

import si.leadorbit.mail.ses.SimulatedSesClient;
import software.amazon.awssdk.auth.credentials.DefaultCredentialsProvider;
import software.amazon.awssdk.core.client.config.ClientOverrideConfiguration;
import software.amazon.awssdk.core.retry.RetryMode;
import software.amazon.awssdk.http.apache.ApacheHttpClient;
import software.amazon.awssdk.regions.Region;
import software.amazon.awssdk.services.s3.S3Client;
import software.amazon.awssdk.services.s3.S3Configuration;
import software.amazon.awssdk.services.s3.presigner.S3Presigner;
import software.amazon.awssdk.services.sesv2.SesV2Client;
import software.amazon.awssdk.services.sqs.SqsClient;
import software.amazon.awssdk.services.sts.StsClient;

/**
 * AWS clients. Credentials come from the default chain (instance role on EC2, env vars locally); keys are
 * never in application.yml. {@code mail.aws.endpoint-override} points S3/SQS at LocalStack for development.
 * SES is replaced by {@link SimulatedSesClient} unless {@code mail.ses.mode=live}.
 */
@Configuration
public class AwsConfig {

    private final MailProperties props;

    public AwsConfig(MailProperties props) {
        this.props = props;
    }

    private Region region() {
        return Region.of(props.aws().region());
    }

    private ClientOverrideConfiguration overrides() {
        return ClientOverrideConfiguration.builder()
                .retryStrategy(RetryMode.STANDARD)
                .apiCallTimeout(Duration.ofSeconds(30))
                .build();
    }

    @Bean
    public SesV2Client sesV2Client() {
        if (!props.ses().live()) {
            return new SimulatedSesClient();
        }
        // SES throttling is handled by our own rate limiter and SQS retries, so the SDK only retries
        // network-level failures (STANDARD mode, 3 attempts) and never sits on a throttled send.
        return SesV2Client.builder()
                .region(region())
                .credentialsProvider(DefaultCredentialsProvider.builder().build())
                .httpClientBuilder(ApacheHttpClient.builder()
                        .maxConnections(512)
                        .connectionTimeout(Duration.ofSeconds(5))
                        .socketTimeout(Duration.ofSeconds(20)))
                .overrideConfiguration(overrides())
                .build();
    }

    @Bean
    public S3Client s3Client() {
        var b = S3Client.builder().region(region()).overrideConfiguration(overrides());
        if (StringUtils.hasText(props.aws().endpointOverride())) {
            b.endpointOverride(URI.create(props.aws().endpointOverride())).forcePathStyle(true);
        }
        return b.build();
    }

    /** Signs upload URLs so the Lead Orbit API streams large recipient files straight to S3. */
    @Bean
    public S3Presigner s3Presigner() {
        var b = S3Presigner.builder().region(region());
        if (StringUtils.hasText(props.aws().endpointOverride())) {
            b.endpointOverride(URI.create(props.aws().endpointOverride()))
                    .serviceConfiguration(S3Configuration.builder().pathStyleAccessEnabled(true).build());
        }
        return b.build();
    }

    @Bean
    public SqsClient sqsClient() {
        var b = SqsClient.builder().region(region())
                .httpClientBuilder(ApacheHttpClient.builder().maxConnections(64))
                .overrideConfiguration(overrides());
        if (StringUtils.hasText(props.aws().endpointOverride())) {
            b.endpointOverride(URI.create(props.aws().endpointOverride()));
        }
        return b.build();
    }

    @Bean
    public StsClient stsClient() {
        var b = StsClient.builder().region(region());
        if (StringUtils.hasText(props.aws().endpointOverride())) {
            b.endpointOverride(URI.create(props.aws().endpointOverride()));
        }
        return b.build();
    }
}
