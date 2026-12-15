package si.leadorbit.mail.domain;

/**
 * One DNS record the customer adds at their DNS provider.
 *
 * @param purpose  DKIM, MAIL_FROM_MX, MAIL_FROM_SPF or DMARC
 * @param required false for records that are recommended, not needed to send
 */
public record DnsRecord(String purpose, String type, String name, String value, boolean required) {
}
