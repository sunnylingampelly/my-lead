package si.leadorbit.mail.configset;

import java.util.List;
import java.util.Objects;
import java.util.regex.Pattern;

import org.springframework.util.StringUtils;

import si.leadorbit.mail.config.MailProperties;
import si.leadorbit.mail.web.ApiException;

/**
 * Everything SES lets a configuration set control. Every field is optional on the way in: a missing field keeps
 * the current value (on update) or the purpose's default (on create).
 *
 * @param customRedirectDomain  the tenant's own click/open tracking domain (CNAME to SES's tracking endpoint);
 *                              blank uses SES's shared tracking domain
 * @param httpsPolicy           REQUIRE, REQUIRE_OPEN_ONLY or OPTIONAL for tracking links (REQUIRE on a custom
 *                              domain needs an HTTPS certificate on it, e.g. CloudFront)
 * @param tlsPolicy             REQUIRE refuses delivery to servers without TLS; OPTIONAL tries TLS first
 * @param sendingPoolName       dedicated IP pool (standard or managed); blank uses the shared pool
 * @param maxDeliverySeconds    give up delivering after this long (300 to 50400)
 * @param reputationMetrics     publish bounce/complaint rates for this set to CloudWatch
 * @param sendingEnabled        false stops every send that names this set
 * @param suppressedReasons     BOUNCE and/or COMPLAINT addresses SES drops before sending
 * @param engagementMetrics     Virtual Deliverability Manager open/click dashboard
 * @param optimizedSharedDelivery VDM Guardian: SES picks the best shared IPs per mailbox provider
 * @param archiveArn            Mail Manager archive that keeps a copy of every message (compliance)
 */
public record ConfigSetSettings(
        String customRedirectDomain,
        String httpsPolicy,
        String tlsPolicy,
        String sendingPoolName,
        Long maxDeliverySeconds,
        Boolean reputationMetrics,
        Boolean sendingEnabled,
        List<String> suppressedReasons,
        Boolean engagementMetrics,
        Boolean optimizedSharedDelivery,
        String archiveArn) {

    private static final Pattern HOST = Pattern.compile("^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\\.)+[a-z]{2,63}$");
    private static final List<String> HTTPS = List.of("REQUIRE", "REQUIRE_OPEN_ONLY", "OPTIONAL");
    private static final List<String> TLS = List.of("REQUIRE", "OPTIONAL");
    private static final List<String> REASONS = List.of("BOUNCE", "COMPLAINT");

    /**
     * Defaults per purpose. Marketing: suppress bounces and complaints, VDM engagement and Guardian on, deliver
     * within 4 hours. Transactional: suppress bounces only (a receipt still reaches someone who once marked a
     * newsletter as spam), give up after 15 minutes (a late login code is useless), no engagement tracking.
     */
    public static ConfigSetSettings defaults(Purpose purpose, MailProperties props) {
        var ses = props.ses();
        if (purpose == Purpose.TRANSACTIONAL) {
            return new ConfigSetSettings(null, "REQUIRE", "OPTIONAL", blankToNull(ses.dedicatedPoolTransactional()),
                    900L, true, true, List.of("BOUNCE"), false, true, blankToNull(ses.archiveArn()));
        }
        return new ConfigSetSettings(null, "REQUIRE", "OPTIONAL", blankToNull(ses.dedicatedPoolMarketing()),
                14_400L, true, true, List.of("BOUNCE", "COMPLAINT"), true, true, blankToNull(ses.archiveArn()));
    }

    /** This, with every non-null field of {@code patch} laid on top. An empty string clears a text field. */
    public ConfigSetSettings merge(ConfigSetSettings patch) {
        if (patch == null) {
            return this;
        }
        return new ConfigSetSettings(
                lower(text(patch.customRedirectDomain, customRedirectDomain)),
                Objects.requireNonNullElse(patch.httpsPolicy, httpsPolicy),
                Objects.requireNonNullElse(patch.tlsPolicy, tlsPolicy),
                text(patch.sendingPoolName, sendingPoolName),
                Objects.requireNonNullElse(patch.maxDeliverySeconds, maxDeliverySeconds),
                Objects.requireNonNullElse(patch.reputationMetrics, reputationMetrics),
                Objects.requireNonNullElse(patch.sendingEnabled, sendingEnabled),
                Objects.requireNonNullElse(patch.suppressedReasons, suppressedReasons),
                Objects.requireNonNullElse(patch.engagementMetrics, engagementMetrics),
                Objects.requireNonNullElse(patch.optimizedSharedDelivery, optimizedSharedDelivery),
                text(patch.archiveArn, archiveArn));
    }

    /** Throws a 422 naming the first wrong field. Call on the merged result. */
    public ConfigSetSettings validate() {
        if (customRedirectDomain != null && !HOST.matcher(customRedirectDomain).matches()) {
            throw ApiException.invalid("BAD_TRACKING_DOMAIN", "customRedirectDomain must be a host name like track.example.com");
        }
        if (!HTTPS.contains(httpsPolicy)) {
            throw ApiException.invalid("BAD_HTTPS_POLICY", "httpsPolicy must be one of " + HTTPS);
        }
        if (!TLS.contains(tlsPolicy)) {
            throw ApiException.invalid("BAD_TLS_POLICY", "tlsPolicy must be one of " + TLS);
        }
        if (maxDeliverySeconds == null || maxDeliverySeconds < 300 || maxDeliverySeconds > 50_400) {
            throw ApiException.invalid("BAD_MAX_DELIVERY", "maxDeliverySeconds must be between 300 and 50400");
        }
        if (!REASONS.containsAll(suppressedReasons)) {
            throw ApiException.invalid("BAD_SUPPRESSION", "suppressedReasons may only contain " + REASONS);
        }
        return this;
    }

    private static String text(String patch, String current) {
        if (patch == null) {
            return current;
        }
        return StringUtils.hasText(patch) ? patch.trim() : null;
    }

    private static String lower(String s) {
        return s == null ? null : s.toLowerCase(java.util.Locale.ROOT);
    }

    private static String blankToNull(String s) {
        return StringUtils.hasText(s) ? s : null;
    }

    public enum Purpose {
        MARKETING, TRANSACTIONAL
    }
}
