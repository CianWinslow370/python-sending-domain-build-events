"""A build event drives DNS provisioning and sending-domain verification."""

import os
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import quote

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field


BASE_URL = "https://api.infrai.cc"


class BuildEvent(BaseModel):
    build_id: str = Field(min_length=1)
    domain: str = Field(min_length=1)
    spf_content: str = Field(min_length=1)
    dkim_name: str = Field(min_length=1)
    dkim_content: str = Field(min_length=1)
    dmarc_content: str = Field(min_length=1)


class ReleaseOperation(BaseModel):
    release_id: str = Field(min_length=1)
    domain: str = Field(min_length=1)


class DomainResult(BaseModel):
    build_id: str
    domain: str
    verification_status: str


class InfraiError(Exception):
    def __init__(self, code: str, detail: Any, status: int):
        self.code, self.detail, self.status = code, detail, status
        super().__init__(code)


class InfraiClient:
    def __init__(self, key: str, transport: httpx.BaseTransport | None = None):
        self.http = httpx.Client(
            base_url=BASE_URL,
            headers={"Authorization": f"Bearer {key}"},
            transport=transport,
            timeout=15,
        )

    def request(self, method: str, path: str, *, operation_id: str | None = None,
                **kwargs: Any) -> Any:
        headers = {"Idempotency-Key": operation_id} if operation_id else {}
        for attempt in range(4):
            response = self.http.request(method=method, url=path, headers=headers, **kwargs)
            if response.status_code == 429 and attempt < 3:
                delay = response.headers.get("Retry-After")
                if delay:
                    try:
                        seconds = float(delay)
                    except ValueError:
                        seconds = (parsedate_to_datetime(delay) - datetime.now(timezone.utc)).total_seconds()
                    time.sleep(max(0.0, seconds))
                else:
                    time.sleep(2 ** attempt)
                continue
            try:
                envelope = response.json()
            except ValueError:
                response.raise_for_status()
                raise ValueError("Expected a JSON response")
            if not envelope.get("ok"):
                error = envelope.get("error") or {}
                raise InfraiError(error.get("code", "REQUEST_REJECTED"), error,
                                  response.status_code)
            response.raise_for_status()
            return envelope["data"]
        raise RuntimeError("Retry budget exhausted")


def onboard(client: InfraiClient, event: BuildEvent) -> DomainResult:
    # Domain lookup supplies the zone_id used by every record operation.
    zone = client.request("GET", "/v1/dns/domain/get", params={"domain": event.domain})
    zone_id = zone["zone_id"]
    records = (
        ("TXT", event.domain, event.spf_content),
        ("CNAME", event.dkim_name, event.dkim_content),
        ("TXT", f"_dmarc.{event.domain}", event.dmarc_content),
    )
    for record_type, name, content in records:
        client.request("PUT", "/v1/dns/record/upsert",
                       json={"zone_id": zone_id, "record_type": record_type,
                             "name": name, "content": content},
                       operation_id=f"{event.build_id}:{record_type}:{name}")
    verification = client.request("POST", "/v1/email/domain/verify",
                                  json={"domain": event.domain},
                                  operation_id=f"{event.build_id}:verify")
    return DomainResult(build_id=event.build_id, domain=event.domain,
                        verification_status=verification["verification"]["status"])


app = FastAPI(title="Sending domain build events")


def client_from_environment() -> InfraiClient:
    return InfraiClient(os.environ["INFRAI_API_KEY"])


@app.exception_handler(InfraiError)
async def infrai_error_handler(_request: Any, error: InfraiError):
    from fastapi.responses import JSONResponse

    status = error.status if 400 <= error.status < 500 else 502
    return JSONResponse(status_code=status, content={"code": error.code, "detail": error.detail})


@app.post("/build-events", response_model=DomainResult)
def receive_build_event(event: BuildEvent):
    return onboard(client_from_environment(), event)


@app.post("/releases/rotate-dkim")
def rotate_release(operation: ReleaseOperation):
    result = client_from_environment().request(
        "POST", f"/v1/email/domain/rotate_dkim/{quote(operation.domain, safe='')}",
        operation_id=f"{operation.release_id}:rotate-dkim")
    return {"release_id": operation.release_id, "domain": operation.domain, "rotation": result}


@app.get("/diagnostics/{message_id}")
def message_diagnostics(message_id: str):
    events = client_from_environment().request(
        "GET", "/v1/email/event/list", params={"message_id": message_id})
    return {"message_id": message_id, "events": events}
