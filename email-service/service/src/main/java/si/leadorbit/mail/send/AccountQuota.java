package si.leadorbit.mail.send;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

import si.leadorbit.mail.config.MailProperties;
import software.amazon.awssdk.services.sesv2.SesV2Client;

/**
 * The SES account's maximum send rate, read from SES every 5 minutes, so raising the quota with AWS speeds up
 * sending without a redeploy. Only a share of it is used ({@code account-rate-headroom}) to leave room for the
 * Lead Orbit API's own SES sends.
 */
@Component
public class AccountQuota {

    private static final Logger log = LoggerFactory.getLogger(AccountQuota.class);

    private final SesV2Client ses;
    private final MailProperties props;
    private volatile double rate;
    private volatile boolean sendingEnabled = true;

    public AccountQuota(SesV2Client ses, MailProperties props) {
        this.ses = ses;
        this.props = props;
        this.rate = props.sending().accountRateFallback();
    }

    public double ratePerSecond() {
        return rate;
    }

    /** False when SES has paused sending for the whole account. */
    public boolean sendingEnabled() {
        return sendingEnabled;
    }

    @Scheduled(fixedDelayString = "PT5M", initialDelay = 0)
    public void refresh() {
        try {
            var acct = ses.getAccount(b -> {
            });
            double max = acct.sendQuota() == null ? props.sending().accountRateFallback() : acct.sendQuota().maxSendRate();
            rate = Math.max(1, max * props.sending().accountRateHeadroom());
            sendingEnabled = !Boolean.FALSE.equals(acct.sendingEnabled());
            log.info("SES account rate {} /s (using {} /s), sending {}", max, rate, sendingEnabled ? "on" : "PAUSED");
        } catch (RuntimeException e) {
            log.warn("Could not read the SES account quota, keeping {} /s: {}", rate, e.getMessage());
        }
    }
}
