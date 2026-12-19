"""Authenticated Alertmanager v4 ingress. Only the local routing table selects a receiver."""

from collections.abc import Awaitable, Callable, Mapping
from secrets import compare_digest
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import AwareDatetime, BaseModel, Field, ValidationError

from opspilot.config.catalog import Catalog

from .lifecycle import Alert


class Entry(BaseModel):
    labels: dict[str, str]
    fingerprint: str = Field(min_length=1)
    status: Literal["firing", "resolved"]
    startsAt: AwareDatetime
    endsAt: AwareDatetime | None = None


class Group(BaseModel):
    version: Literal["4"]
    receiver: str
    alerts: list[Entry]
    truncatedAlerts: Literal[0] = 0


def install(
    app: FastAPI,
    *,
    source: str,
    token: str,
    catalog: Catalog | None = None,
    routes: Mapping[str, str],
    receive: Callable[[list[Alert]], Awaitable[None]],
) -> None:
    if (
        not token.strip()
        or not source.strip()
        or not routes
        or not all(service.strip() and group.strip() for service, group in routes.items())
    ):
        raise ValueError("source, token and service-to-receiver routes required")
    trusted = dict(routes)

    @app.post("/webhooks/alertmanager", status_code=202)
    async def webhook(
        group: Group, auth: Annotated[HTTPAuthorizationCredentials, Depends(HTTPBearer())]
    ) -> dict[str, int]:
        if not compare_digest(auth.credentials.encode(), token.encode()):
            raise HTTPException(401, "Invalid source")
        if group.receiver not in trusted.values():
            raise HTTPException(403, "Unknown receiver")
        alerts = []
        for item in group.alerts:
            labels = item.labels
            service = labels.get("service", "")
            severity = labels.get("severity")
            kind = labels.get("alertname")
            target = None
            if catalog:
                try:
                    target = catalog.resolve(
                        service, labels.get("environment"), labels.get("instance")
                    ).target
                except ValueError:
                    continue
            if (
                trusted.get(target.key if target else service) != group.receiver
                or not kind
                or severity not in ("critical", "warning")
            ):
                continue
            if item.status == "resolved" and item.endsAt is None:
                raise HTTPException(422, "Missing resolution time")
            try:
                alerts.append(
                    Alert(
                        source=source,
                        target=target,
                        fingerprint=item.fingerprint,
                        start=item.startsAt,
                        service=service,
                        kind=kind,
                        severity="critical" if severity == "critical" else "warning",
                        resolved=item.endsAt if item.status == "resolved" else None,
                    )
                )
            except ValidationError as exc:
                raise HTTPException(422, "Invalid alert window") from exc
        if alerts:
            await receive(alerts)
        return {"forwarded": len(alerts)}
