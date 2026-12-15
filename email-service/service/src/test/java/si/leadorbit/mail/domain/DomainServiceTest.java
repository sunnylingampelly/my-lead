package si.leadorbit.mail.domain;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.time.Instant;
import java.util.List;

import org.junit.jupiter.api.Test;

import si.leadorbit.mail.send.MessageSenderTest;
import si.leadorbit.mail.web.ApiException;

class DomainServiceTest {

    private final DomainService service = new DomainService(null, null, null, null, null,
            MessageSenderTest.props(null, null));

    @Test
    void normalizesDomains() {
        assertThat(DomainService.normalize("  Mail.ACME.in. ")).isEqualTo("mail.acme.in");
        assertThatThrownBy(() -> DomainService.normalize("acme")).isInstanceOf(ApiException.class);
        assertThatThrownBy(() -> DomainService.normalize("http://acme.in")).isInstanceOf(ApiException.class);
    }

    @Test
    void easyDkimRecords() {
        var d = new DomainRecord("1", "org", "acme.in", "arn", "EASY_DKIM", null, null, List.of("aaa", "bbb", "ccc"),
                "PENDING", false, "bounce.acme.in", "PENDING", "set", null, Instant.now());
        var recs = service.dnsRecords(d);
        assertThat(recs).filteredOn(r -> r.purpose().equals("DKIM")).hasSize(3)
                .first().satisfies(r -> {
                    assertThat(r.type()).isEqualTo("CNAME");
                    assertThat(r.name()).isEqualTo("aaa._domainkey.acme.in");
                    assertThat(r.value()).isEqualTo("aaa.dkim.amazonses.com");
                });
        assertThat(recs).anySatisfy(r -> {
            assertThat(r.type()).isEqualTo("MX");
            assertThat(r.name()).isEqualTo("bounce.acme.in");
            assertThat(r.value()).isEqualTo("10 feedback-smtp.ap-south-1.amazonses.com");
        });
        assertThat(recs).anySatisfy(r -> assertThat(r.value()).isEqualTo("v=spf1 include:amazonses.com ~all"));
        assertThat(recs).filteredOn(r -> r.purpose().equals("DMARC")).singleElement()
                .satisfies(r -> assertThat(r.required()).isFalse());
    }

    @Test
    void byoDkimRecord() {
        var d = new DomainRecord("1", "org", "acme.in", "arn", "BYODKIM", "lo1", "MIIBpub", List.of(),
                "PENDING", false, null, null, "set", null, Instant.now());
        var recs = service.dnsRecords(d);
        assertThat(recs).first().satisfies(r -> {
            assertThat(r.type()).isEqualTo("TXT");
            assertThat(r.name()).isEqualTo("lo1._domainkey.acme.in");
            assertThat(r.value()).isEqualTo("v=DKIM1; k=rsa; p=MIIBpub");
        });
        assertThat(recs).noneMatch(r -> r.purpose().startsWith("MAIL_FROM"));
    }
}
