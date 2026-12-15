package si.leadorbit.mail.configset;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.util.List;

import org.junit.jupiter.api.Test;

import si.leadorbit.mail.config.MailProperties;
import si.leadorbit.mail.send.MessageSenderTest;
import si.leadorbit.mail.web.ApiException;
import software.amazon.awssdk.services.sesv2.model.FeatureStatus;
import software.amazon.awssdk.services.sesv2.model.SuppressionListReason;

class ConfigSetSettingsTest {

    private final MailProperties props = MessageSenderTest.props(null, null);

    @Test
    void purposesHaveDifferentDefaults() {
        var m = ConfigSetSettings.defaults(ConfigSetSettings.Purpose.MARKETING, props);
        var t = ConfigSetSettings.defaults(ConfigSetSettings.Purpose.TRANSACTIONAL, props);
        assertThat(m.suppressedReasons()).containsExactly("BOUNCE", "COMPLAINT");
        assertThat(t.suppressedReasons()).containsExactly("BOUNCE");
        assertThat(m.maxDeliverySeconds()).isEqualTo(14_400L);
        assertThat(t.maxDeliverySeconds()).isEqualTo(900L);
        assertThat(m.engagementMetrics()).isTrue();
        assertThat(t.engagementMetrics()).isFalse();
    }

    @Test
    void mergeKeepsWhatIsNotGivenAndBlankClears() {
        var base = ConfigSetSettings.defaults(ConfigSetSettings.Purpose.MARKETING, props)
                .merge(new ConfigSetSettings("Track.Acme.IN", null, null, null, null, null, null, null, null, null, null));
        assertThat(base.customRedirectDomain()).isEqualTo("track.acme.in");
        var next = base.merge(new ConfigSetSettings("", null, "REQUIRE", null, 600L, null, null, null, null, null, null));
        assertThat(next.customRedirectDomain()).isNull();
        assertThat(next.tlsPolicy()).isEqualTo("REQUIRE");
        assertThat(next.maxDeliverySeconds()).isEqualTo(600L);
        assertThat(next.suppressedReasons()).containsExactly("BOUNCE", "COMPLAINT");
    }

    @Test
    void validateRejectsBadValues() {
        var base = ConfigSetSettings.defaults(ConfigSetSettings.Purpose.MARKETING, props);
        assertThatThrownBy(() -> base.merge(new ConfigSetSettings(null, null, null, null, 100L, null, null, null,
                null, null, null)).validate()).isInstanceOf(ApiException.class).hasMessageContaining("maxDeliverySeconds");
        assertThatThrownBy(() -> base.merge(new ConfigSetSettings("not a host", null, null, null, null, null, null,
                null, null, null, null)).validate()).isInstanceOf(ApiException.class);
        assertThatThrownBy(() -> base.merge(new ConfigSetSettings(null, "SOMETIMES", null, null, null, null, null,
                null, null, null, null)).validate()).isInstanceOf(ApiException.class);
        assertThatThrownBy(() -> base.merge(new ConfigSetSettings(null, null, null, null, null, null, null,
                List.of("SPAM"), null, null, null)).validate()).isInstanceOf(ApiException.class);
    }

    @Test
    void createRequestCarriesEveryOption() {
        var s = ConfigSetSettings.defaults(ConfigSetSettings.Purpose.MARKETING, props)
                .merge(new ConfigSetSettings("track.acme.in", "REQUIRE", "REQUIRE", "acme-pool", 7200L, true, true,
                        null, true, true, "arn:aws:ses:ap-south-1:1:mailmanager-archive/a-1"))
                .validate();
        var req = ConfigurationSetService.buildCreateRequest("leadorbit-org-marketing", "org",
                ConfigSetSettings.Purpose.MARKETING, s);
        assertThat(req.configurationSetName()).isEqualTo("leadorbit-org-marketing");
        assertThat(req.trackingOptions().customRedirectDomain()).isEqualTo("track.acme.in");
        assertThat(req.trackingOptions().httpsPolicyAsString()).isEqualTo("REQUIRE");
        assertThat(req.deliveryOptions().tlsPolicyAsString()).isEqualTo("REQUIRE");
        assertThat(req.deliveryOptions().sendingPoolName()).isEqualTo("acme-pool");
        assertThat(req.deliveryOptions().maxDeliverySeconds()).isEqualTo(7200L);
        assertThat(req.reputationOptions().reputationMetricsEnabled()).isTrue();
        assertThat(req.sendingOptions().sendingEnabled()).isTrue();
        assertThat(req.suppressionOptions().suppressedReasons())
                .containsExactly(SuppressionListReason.BOUNCE, SuppressionListReason.COMPLAINT);
        assertThat(req.vdmOptions().dashboardOptions().engagementMetrics()).isEqualTo(FeatureStatus.ENABLED);
        assertThat(req.vdmOptions().guardianOptions().optimizedSharedDelivery()).isEqualTo(FeatureStatus.ENABLED);
        assertThat(req.archivingOptions().archiveArn()).endsWith("a-1");
        assertThat(req.tags()).hasSize(2);
    }

    @Test
    void noTrackingDomainMeansNoTrackingOptions() {
        var s = ConfigSetSettings.defaults(ConfigSetSettings.Purpose.TRANSACTIONAL, props).validate();
        var req = ConfigurationSetService.buildCreateRequest("n", "org", ConfigSetSettings.Purpose.TRANSACTIONAL, s);
        assertThat(req.trackingOptions()).isNull();
        assertThat(req.archivingOptions()).isNull();
    }
}
