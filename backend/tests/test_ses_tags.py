"""SES message tags: only letters, digits, _ - . @ are allowed in names and values."""
import re

from app.providers.email.base import OutboundEmail
from app.providers.email.ses import SesEmailProvider, ses_tags

SAFE = re.compile(r"^[A-Za-z0-9_.@-]+$")


def test_name_value_tags_are_split():
    assert ses_tags(("campaign:cbb81e84-102d-4105-895b-650908fe51ce",)) == [
        {"Name": "campaign", "Value": "cbb81e84-102d-4105-895b-650908fe51ce"}]
    assert ses_tags(("system:booking_confirmed",)) == [{"Name": "system", "Value": "booking_confirmed"}]


def test_plain_tags_and_several_tags():
    assert ses_tags(("crm_one_off", "campaign:abc")) == [
        {"Name": "kind", "Value": "crm_one_off"}, {"Name": "campaign", "Value": "abc"}]


def test_unsafe_characters_are_replaced_and_names_are_unique():
    out = ses_tags(("campaign:a b/c:d", "campaign:second", "we ird:x!"))
    assert out == [{"Name": "campaign", "Value": "a_b_c_d"}, {"Name": "we_ird", "Value": "x_"}]
    for t in out:
        assert SAFE.match(t["Name"]) and SAFE.match(t["Value"])


def test_at_most_ten_tags():
    assert len(ses_tags([f"k{i}:v" for i in range(15)])) == 10


def test_send_passes_safe_tags_to_ses():
    p = SesEmailProvider.__new__(SesEmailProvider)
    p._configuration_set = None
    sent = {}

    class Client:
        def send_email(self, **kw):
            sent.update(kw)
            return {"MessageId": "m1"}

    p._client = Client()
    res = p.send(OutboundEmail(from_email="hello@leadorbit.si", from_name="Lead Orbit", to_email="a@example.com",
                               subject="s", html="<p>h</p>", text="h", tags=("campaign:cbb81e84-102d",)))
    assert res.accepted
    assert sent["EmailTags"] == [{"Name": "campaign", "Value": "cbb81e84-102d"}]
