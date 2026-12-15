package si.leadorbit.mail.send;

import static org.assertj.core.api.Assertions.assertThat;

import java.util.Map;

import org.junit.jupiter.api.Test;

class RendererTest {

    @Test
    void replacesTagsAndFallbacks() {
        var vars = Map.of("first_name", "Asha", "city", " ");
        assertThat(Renderer.render("Hi {{first_name}} from {{ city | Pune }}{{missing}}!", vars, false))
                .isEqualTo("Hi Asha from Pune!");
    }

    @Test
    void escapesValuesOnlyInHtml() {
        var vars = Map.of("name", "<b>Tom & Co</b>");
        assertThat(Renderer.render("<p>{{name}}</p>", vars, true)).isEqualTo("<p>&lt;b&gt;Tom &amp; Co&lt;/b&gt;</p>");
        assertThat(Renderer.render("{{name}}", vars, false)).isEqualTo("<b>Tom & Co</b>");
    }

    @Test
    void dollarSignsInValuesAreLiteral() {
        assertThat(Renderer.render("Pay {{amt}}", Map.of("amt", "$5 \\ $1"), false)).isEqualTo("Pay $5 \\ $1");
    }

    @Test
    void templateWithoutTagsIsReturnedAsIs() {
        assertThat(Renderer.render("plain", Map.of(), true)).isEqualTo("plain");
        assertThat(Renderer.render(null, Map.of(), true)).isNull();
    }
}
