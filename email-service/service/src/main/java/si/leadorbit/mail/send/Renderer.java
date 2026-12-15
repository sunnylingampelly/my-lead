package si.leadorbit.mail.send;

import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.springframework.web.util.HtmlUtils;

/**
 * Merge tags: {@code {{first_name}}} and {@code {{first_name|there}}} (fallback when the value is missing or
 * blank). Values are HTML-escaped in the HTML body and left as they are in the subject and text body.
 * Unknown tags without a fallback become empty, never the raw tag.
 */
public final class Renderer {

    private static final Pattern TAG = Pattern.compile("\\{\\{\\s*([a-zA-Z0-9_.]+)\\s*(?:\\|([^}]*))?}}");

    private Renderer() {
    }

    public static String render(String template, Map<String, String> vars, boolean html) {
        if (template == null || template.indexOf("{{") < 0) {
            return template;
        }
        Matcher m = TAG.matcher(template);
        var out = new StringBuilder(template.length() + 64);
        while (m.find()) {
            String v = vars.get(m.group(1));
            if (v == null || v.isBlank()) {
                v = m.group(2) == null ? "" : m.group(2).trim();
            }
            m.appendReplacement(out, Matcher.quoteReplacement(html ? HtmlUtils.htmlEscape(v) : v));
        }
        m.appendTail(out);
        return out.toString();
    }
}
