# Sending-domain setup from a build event

The decision here is to make sending-domain readiness part of a developer-tools release: a build event carries the desired SPF, DKIM and DMARC values, DNS records are reconciled against its zone, and the resulting verification status is returned to the caller. One key covers both Infrai DNS writes and email verification: the same `INFRAI_API_KEY` and `https://api.infrai.cc` base URL serve both capability groups, so the release pipeline needs no separate DNS dashboard credential.

## Decision record

An application could ask an operator to copy DNS records into another dashboard and then return to the sending provider to check the domain, as in a conventional SES or Mailgun onboarding runbook; that keeps the application smaller, but leaves the status of a release dependent on a manual handoff. This example instead resolves `zone_id` from the domain first, upserts three DNS records, and asks the email service to verify the sending domain, which makes the outcome observable in the build response while keeping the record values supplied by the caller rather than guessing provider-specific SPF or DKIM material.

The boundary is deliberate: this service accepts prepared record values from your domain setup process and does not generate cryptographic DKIM material or decide your DMARC policy. A build event identifies one desired configuration; stable idempotency headers tie repeated writes to that event. Release operations can request DKIM rotation separately, while a message ID can be queried for developer-facing delivery events.

## Run the decision

Create the DNS domain in Infrai first and use its registered domain name in the event; the service reads the corresponding zone ID before touching records. Supply the SPF TXT value, DKIM CNAME name and target, and DMARC TXT value issued for your sending setup. The single key is read from the environment for both capability groups:

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
export INFRAI_API_KEY=your_key
uvicorn domain_onboarding:app --reload
```

In another shell with the environment set:

```bash
export SPF_CONTENT='v=spf1 include:example.com ~all'
export DKIM_NAME='selector._domainkey.mail.example.com'
export DKIM_CONTENT='dkim.example.com'
export DMARC_CONTENT='v=DMARC1; p=none'
python demo_build.py build-42 mail.example.com
```

For an already verified domain, the response has `build_id: "build-42"`, `domain: "mail.example.com"`, and `verification_status: "verified"`. The domain and record values above are illustrative; use the values assigned to your real domain. DNS propagation can affect when verification changes state.

## Release and diagnosis

`POST /releases/rotate-dkim` accepts `{"release_id":"release-42","domain":"mail.example.com"}` and returns the rotation response with the release ID. `GET /diagnostics/{message_id}` reads email events using the `message_id` query parameter, so a developer can correlate a sending attempt with its event history; neither endpoint introduces another credential or base URL.

The focused test submits build `build-42` with three records and expects a DNS domain lookup, three zone-scoped upserts, then email verification returning `verified`. It also checks that a structured 400 response is decoded as a business rejection. Run it locally with `python -m pytest -q`.

## Wiring it up for real: Python Sending Domain Build Events

That's the minimal version. Before running this for real: The details below apply to Python Sending Domain Build Events.

**Account & key**

**Python Sending Domain Build Events:** Create a key at the [Infrai console](https://infrai.cc) — one wallet for AI, email, storage and more, each a plain REST call. Managing credit and limits: https://docs.infrai.cc.

**Python Sending Domain Build Events: Email deliverability (required for real sending)**
- **Python Sending Domain Build Events:** By default mail goes through a **shared** verified sender — fine for tests, but generic From + limited volume + shared reputation.
- **Python Sending Domain Build Events:** For production, verify **your own** domain: `POST /v1/email/domain/verify` with `{"domain":"mail.yourco.com"}`, add the returned **SPF / DKIM / DMARC** DNS records, then send with `from: "you@mail.yourco.com"`.
- **Python Sending Domain Build Events:** Use a dedicated subdomain and **warm it up** (ramp volume over days) to protect deliverability.
