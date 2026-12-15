package si.leadorbit.mail.send;

import java.nio.charset.StandardCharsets;
import java.security.InvalidKeyException;
import java.security.NoSuchAlgorithmException;
import java.util.Base64;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

import org.springframework.stereotype.Component;
import org.springframework.util.StringUtils;

import si.leadorbit.mail.config.MailProperties;

/**
 * One-click unsubscribe links (RFC 8058, required by Gmail and Yahoo for bulk senders). The token is
 * {@code base64url(organizationId|jobId|email).base64url(HMAC-SHA256)}; the Lead Orbit API verifies it with the
 * same secret and records the opt-out. This service only builds links.
 */
@Component
public class UnsubscribeLinks {

    private final String base;
    private final byte[] secret;

    public UnsubscribeLinks(MailProperties props) {
        this.base = props.sending().unsubscribeBaseUrl();
        String s = props.sending().unsubscribeSecret();
        this.secret = StringUtils.hasText(s) ? s.getBytes(StandardCharsets.UTF_8) : null;
    }

    public boolean enabled() {
        return secret != null && StringUtils.hasText(base);
    }

    public String url(String organizationId, String jobId, String email) {
        var enc = Base64.getUrlEncoder().withoutPadding();
        byte[] payload = (organizationId + "|" + jobId + "|" + email).getBytes(StandardCharsets.UTF_8);
        return base + (base.contains("?") ? "&" : "?") + "t=" + enc.encodeToString(payload) + "."
                + enc.encodeToString(hmac(payload));
    }

    private byte[] hmac(byte[] payload) {
        try {
            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(secret, "HmacSHA256"));
            return mac.doFinal(payload);
        } catch (NoSuchAlgorithmException | InvalidKeyException e) {
            throw new IllegalStateException(e);
        }
    }
}
