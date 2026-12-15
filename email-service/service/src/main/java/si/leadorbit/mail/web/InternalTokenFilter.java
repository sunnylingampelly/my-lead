package si.leadorbit.mail.web;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;

import org.springframework.core.annotation.Order;
import org.springframework.stereotype.Component;
import org.springframework.util.StringUtils;
import org.springframework.web.filter.OncePerRequestFilter;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import si.leadorbit.mail.config.MailProperties;

/**
 * This service is internal: only the Lead Orbit API calls it, with {@code X-Internal-Token}. The Lead Orbit
 * API has already checked the user, the organization and the permission; the organization id in the path is
 * trusted because the caller is. If no token is configured every request is refused (fail closed).
 * Health checks under /actuator/health stay open for the load balancer.
 */
@Component
@Order(1)
public class InternalTokenFilter extends OncePerRequestFilter {

    private final byte[] token;

    public InternalTokenFilter(MailProperties props) {
        this.token = StringUtils.hasText(props.internalToken())
                ? props.internalToken().getBytes(StandardCharsets.UTF_8) : null;
    }

    @Override
    protected boolean shouldNotFilter(HttpServletRequest request) {
        String path = request.getRequestURI();
        return path.equals("/actuator/health") || path.startsWith("/actuator/health/");
    }

    @Override
    protected void doFilterInternal(HttpServletRequest req, HttpServletResponse res, FilterChain chain)
            throws ServletException, IOException {
        String given = req.getHeader("X-Internal-Token");
        if (token == null || given == null
                || !MessageDigest.isEqual(token, given.getBytes(StandardCharsets.UTF_8))) {
            res.setStatus(HttpServletResponse.SC_UNAUTHORIZED);
            res.setContentType("application/json");
            res.getWriter().write("{\"code\":\"UNAUTHORIZED\",\"message\":\"Missing or wrong internal token\"}");
            return;
        }
        chain.doFilter(req, res);
    }
}
