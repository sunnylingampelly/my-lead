"""Amazon SES v2 adapter. boto3 is imported lazily so it is only required when SES is used."""
import re

from app.providers.email.base import EmailProvider, OutboundEmail, SendResult, TransientProviderError

_TRANSIENT_CODES = {"Throttling", "ThrottlingException", "TooManyRequestsException", "ServiceUnavailable",
                    "InternalFailure", "LimitExceededException"}


_TAG_UNSAFE = re.compile(r"[^A-Za-z0-9_.@-]")


def ses_tags(tags) -> list[dict]:
    """Our tags ("campaign:<id>", "system:invoice", "form_autoreply") as SES message tags.

    SES allows only letters, digits, "_", "-", "." and "@" in tag names and values, so "name:value" becomes
    Name=name, Value=value, a plain tag becomes Name="kind", and anything else is replaced with "_". Names are
    unique (first one wins) and there are at most 10 tags.
    """
    out: dict[str, str] = {}
    for t in tags:
        name, sep, value = str(t).partition(":")
        if not sep:
            name, value = "kind", name
        name = _TAG_UNSAFE.sub("_", name.strip())[:256] or "tag"
        value = _TAG_UNSAFE.sub("_", value.strip())[:256] or "_"
        out.setdefault(name, value)
        if len(out) == 10:
            break
    return [{"Name": n, "Value": v} for n, v in out.items()]


def _raw_mime(message: OutboundEmail) -> bytes:
    """A MIME message for sends with attachments (SES Simple content carries none)."""
    from email.message import EmailMessage
    from email.utils import formataddr

    m = EmailMessage()
    m["Subject"] = message.subject
    m["From"] = formataddr((message.from_name, message.from_email))
    m["To"] = formataddr((message.to_name or "", message.to_email))
    if message.reply_to:
        m["Reply-To"] = message.reply_to
    for k, v in message.headers.items():
        m[k] = v
    m.set_content(message.text)
    m.add_alternative(message.html, subtype="html")
    for name, ctype, data in message.attachments:
        main, _, sub = ctype.partition("/")
        m.add_attachment(data, maintype=main, subtype=sub or "octet-stream", filename=name)
    return m.as_bytes()


class SesEmailProvider(EmailProvider):
    name = "ses"

    def __init__(self, region: str, access_key_id: str | None = None, secret_access_key: str | None = None,
                 configuration_set: str | None = None):
        import boto3

        self._client = boto3.client(
            "sesv2",
            region_name=region,
            aws_access_key_id=access_key_id,
            aws_secret_access_key=secret_access_key,
        )
        self._configuration_set = configuration_set

    def send(self, message: OutboundEmail) -> SendResult:
        from botocore.exceptions import BotoCoreError, ClientError

        kwargs: dict = {
            "FromEmailAddress": f"{message.from_name} <{message.from_email}>",
            "Destination": {"ToAddresses": [message.to_email]},
            "Content": {
                "Simple": {
                    "Subject": {"Data": message.subject, "Charset": "UTF-8"},
                    "Body": {
                        "Html": {"Data": message.html, "Charset": "UTF-8"},
                        "Text": {"Data": message.text, "Charset": "UTF-8"},
                    },
                    "Headers": [{"Name": k, "Value": v} for k, v in message.headers.items()],
                }
            },
        }
        if message.attachments:
            kwargs["Content"] = {"Raw": {"Data": _raw_mime(message)}}
        if message.reply_to:
            kwargs["ReplyToAddresses"] = [message.reply_to]
        if self._configuration_set:
            kwargs["ConfigurationSetName"] = self._configuration_set
        if message.tags:
            kwargs["EmailTags"] = ses_tags(message.tags)
        try:
            resp = self._client.send_email(**kwargs)
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "ClientError")
            if code in _TRANSIENT_CODES:
                raise TransientProviderError(f"ses {code}") from exc
            return SendResult(accepted=False, provider=self.name, error_code=code,
                              error_message=str(exc.response.get("Error", {}).get("Message", ""))[:500],
                              permanent_failure=True)
        except BotoCoreError as exc:
            raise TransientProviderError(f"ses {type(exc).__name__}") from exc
        return SendResult(accepted=True, provider=self.name, provider_message_id=resp.get("MessageId"))
