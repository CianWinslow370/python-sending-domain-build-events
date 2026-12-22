import httpx
import pytest

from domain_onboarding import BuildEvent, InfraiClient, InfraiError, onboard


def test_build_event_writes_records_before_verification():
    calls = []

    def reply(request):
        calls.append(request)
        if request.url.path == "/v1/dns/domain/get":
            data = {"zone_id": "zone-42"}
        elif request.url.path == "/v1/email/domain/verify":
            data = {"verification": {"status": "verified"}}
        else:
            data = {"record_id": "record-42"}
        return httpx.Response(200, json={"ok": True, "data": data,
                                         "error": None, "metadata": {}})

    client = InfraiClient("test-key", transport=httpx.MockTransport(reply))
    event = BuildEvent(build_id="build-42", domain="mail.example.com",
                       spf_content="v=spf1 include:example.com ~all",
                       dkim_name="selector._domainkey.mail.example.com",
                       dkim_content="dkim.example.com",
                       dmarc_content="v=DMARC1; p=none")
    result = onboard(client, event)

    assert result.verification_status == "verified"
    assert [call.method for call in calls] == ["GET", "PUT", "PUT", "PUT", "POST"]
    assert calls[0].url.params["domain"] == event.domain
    for call in calls[1:4]:
        assert call.headers["Idempotency-Key"].startswith("build-42:")
        assert call.url.path == "/v1/dns/record/upsert"
        assert call.read() and b'"zone_id":"zone-42"' in call.content
    assert calls[4].url.path == "/v1/email/domain/verify"


def test_business_rejection_is_decoded_before_http_error():
    def reply(_request):
        return httpx.Response(400, json={"ok": False, "data": None,
                                         "error": {"code": "INVALID_ARGUMENT"},
                                         "metadata": {}})

    client = InfraiClient("test-key", transport=httpx.MockTransport(reply))
    with pytest.raises(InfraiError) as caught:
        client.request("GET", "/v1/dns/domain/get", params={"domain": "example.com"})
    assert caught.value.status == 400
