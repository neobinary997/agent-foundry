"""Trusted target configuration. Request fields are selectors, never query templates."""

from typing import Annotated, Literal, Self

from pydantic import Field, PositiveFloat, model_validator

from opspilot.runtime.state import Value

Name = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,96}$")]
Metric = Annotated[str, Field(pattern=r"^[a-zA-Z_][a-zA-Z0-9_]{0,95}$")]


class Target(Value):
    service: Name
    environment: Name
    instance: Name

    @property
    def key(self) -> str:
        # Existing conversations and checkpoint identifiers must remain readable.
        return (
            self.service if self == ORDERS else f"{self.service}/{self.environment}/{self.instance}"
        )

    @property
    def title(self) -> str:
        return "订单服务 · orders" if self == ORDERS else self.key


ORDERS = Target(service="orders", environment="dev", instance="orders-1")


class Service(Value):
    target: Target
    receiver: Name
    metric_prefix: Metric | None = None
    pool_prefix: Metric = "hikaricp_connections"
    log_service: Name | None = None
    toolsets: frozenset[Name] = frozenset({"snapshot", "runbooks"})
    gauges: frozenset[Metric] = Field(default_factory=frozenset, max_length=32)
    log_events: frozenset[Name] = Field(default_factory=frozenset, max_length=32)
    runbooks: dict[Name, Annotated[str, Field(min_length=1, max_length=500)]] = Field(
        default_factory=dict, max_length=32
    )
    alert_family: Name = "latency"
    critical_signals: frozenset[Name] = frozenset({"pool", "sql"})
    capabilities: frozenset[Literal["pool", "slow_sql", "downstream"]] = frozenset(
        {"pool", "slow_sql", "downstream"}
    )
    slow_ms: PositiveFloat = 500
    ratio: float = Field(default=2, gt=1)
    increase_ms: PositiveFloat = 100
    wait_ms: PositiveFloat = 600
    acquire_ms: PositiveFloat = 250

    @property
    def prefix(self) -> str:
        return self.metric_prefix or self.target.service.replace("-", "_")

    @property
    def checks(self) -> tuple[str, ...]:
        if "snapshot" not in self.toolsets:
            return ()
        return tuple(
            k
            for k in ("pool", "pool_logs", "slow_sql", "downstream")
            if ("pool" if k == "pool_logs" else k) in self.capabilities
        )


DEFAULT_SERVICE = Service(target=ORDERS, receiver="orders-oncall")


class Catalog(Value):
    entries: tuple[Service, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def unique(self) -> Self:
        if len({item.target for item in self.entries}) != len(self.entries):
            raise ValueError("duplicate diagnostic target")
        streams = {
            (item.log_service or item.target.service, item.target.environment, item.target.instance)
            for item in self.entries
        }
        if len(streams) != len(self.entries):
            raise ValueError("ambiguous log stream")
        return self

    def resolve(
        self, service: str, environment: str | None = None, instance: str | None = None
    ) -> Service:
        matches = [
            item
            for item in self.entries
            if item.target.service == service
            and (environment is None or item.target.environment == environment)
            and (instance is None or item.target.instance == instance)
        ]
        if len(matches) != 1:
            raise ValueError("unregistered or ambiguous target")
        return matches[0]

    def lookup(self, target: Target) -> Service:
        return self.resolve(target.service, target.environment, target.instance)


DEFAULT_CATALOG = Catalog(entries=(DEFAULT_SERVICE,))
