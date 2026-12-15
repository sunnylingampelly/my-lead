package si.leadorbit.mail.ses;

import org.springframework.stereotype.Component;
import org.springframework.util.StringUtils;

import si.leadorbit.mail.config.MailProperties;
import software.amazon.awssdk.services.sts.StsClient;

/**
 * Builds the ARNs SES tenants are associated with. The account id comes from {@code mail.aws.account-id}, or
 * once from STS when that is blank (simulation mode uses a fixed fake account).
 */
@Component
public class AwsArns {

    private final MailProperties props;
    private final StsClient sts;
    private volatile String accountId;

    public AwsArns(MailProperties props, StsClient sts) {
        this.props = props;
        this.sts = sts;
    }

    String accountId() {
        if (accountId == null) {
            synchronized (this) {
                if (accountId == null) {
                    if (StringUtils.hasText(props.aws().accountId())) {
                        accountId = props.aws().accountId();
                    } else if (!props.ses().live()) {
                        accountId = "000000000000";
                    } else {
                        accountId = sts.getCallerIdentity().account();
                    }
                }
            }
        }
        return accountId;
    }

    private String base() {
        return "arn:aws:ses:" + props.aws().region() + ":" + accountId() + ":";
    }

    public String identity(String domain) {
        return base() + "identity/" + domain;
    }

    public String configurationSet(String name) {
        return base() + "configuration-set/" + name;
    }
}
