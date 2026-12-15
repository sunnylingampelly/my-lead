package si.leadorbit.mail.send;

import java.util.List;

import org.springframework.core.io.ClassPathResource;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.data.redis.core.script.DefaultRedisScript;
import org.springframework.stereotype.Component;

/**
 * Distributed rate limit shared by every instance of this service (Redis token buckets): the SES account rate
 * and each tenant's own rate. One tenant's big campaign can use at most its own rate, so the others keep
 * sending. Waiting happens on virtual threads, so a blocked send costs no platform thread.
 */
@Component
public class RateLimiter {

    private final StringRedisTemplate redis;
    private final AccountQuota quota;
    private final DefaultRedisScript<Long> script;

    public RateLimiter(StringRedisTemplate redis, AccountQuota quota) {
        this.redis = redis;
        this.quota = quota;
        this.script = new DefaultRedisScript<>();
        this.script.setLocation(new ClassPathResource("ratelimit.lua"));
        this.script.setResultType(Long.class);
    }

    /** Block until both the account and the tenant allow one more email. */
    public void acquire(String organizationId, double tenantRate) throws InterruptedException {
        double accountRate = quota.ratePerSecond();
        double rate = Math.min(tenantRate, accountRate);
        while (true) {
            Long wait = redis.execute(script, List.of("mail:rl:account", "mail:rl:tenant:" + organizationId),
                    String.valueOf(accountRate), String.valueOf(rate));
            if (wait == null || wait <= 0) {
                return;
            }
            Thread.sleep(Math.min(wait, 1000));
        }
    }
}
