"""Settings for the local development service."""

from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

from opspilot.runtime import Limits

from .catalog import DEFAULT_CATALOG, DEFAULT_SERVICE, Catalog


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore", hide_input_in_errors=True)
    catalog: Catalog = DEFAULT_CATALOG
    feishu_receivers: dict[str, SecretStr] = Field(default_factory=dict)
    diagnosis_limits: Limits = Field(default_factory=Limits)
    database_url: SecretStr
    alert_webhook_secret: SecretStr
    report_access_token: SecretStr
    app_base_url: str = "http://127.0.0.1:18090"
    prometheus_url: Literal["http://127.0.0.1:19090", "http://127.0.0.1:29090"] = (
        "http://127.0.0.1:19090"
    )
    loki_url: Literal["http://127.0.0.1:13100"] = "http://127.0.0.1:13100"
    llm_mode: Literal["offline", "openai"] = "offline"
    llm_api_key: SecretStr = SecretStr("")
    llm_base_url: SecretStr = SecretStr("")
    llm_model: str = ""
    llm_timeout: float = Field(default=30, gt=0, allow_inf_nan=False)
    feishu_enabled: bool = False
    feishu_app_id: SecretStr = SecretStr("")
    feishu_app_secret: SecretStr = SecretStr("")
    feishu_chat_id: SecretStr = SecretStr("")

    @field_validator("app_base_url")
    @classmethod
    def local_origin(cls, value: str) -> str:
        url = urlsplit(value)
        if not url.port or value != f"http://127.0.0.1:{url.port}":
            raise ValueError("expected local service URL with port")
        return value

    @field_validator("database_url")
    @classmethod
    def local_db(cls, value: SecretStr) -> SecretStr:
        try:
            url = make_url(value.get_secret_value())
            if (
                url.drivername == "postgresql+psycopg"
                and url.host == "127.0.0.1"
                and url.database == "queue11_dev"
                and url.port
                and 0 < url.port <= 65535
                and not url.query
            ):
                return value
        except (ArgumentError, ValueError):
            raise ValueError("invalid development database URL") from None
        raise ValueError("expected local queue11_dev")

    @field_validator("alert_webhook_secret", "report_access_token")
    @classmethod
    def credential(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value()
        if len(raw) < 32 or not all("!" <= c <= "~" for c in raw):
            raise ValueError("expected at least 32 printable ASCII characters without spaces")
        return value

    def model_post_init(self, context: object) -> None:
        if self.alert_webhook_secret == self.report_access_token:
            raise ValueError("REPORT_ACCESS_TOKEN must differ from ALERT_WEBHOOK_SECRET")
        required: dict[str, str] = {}
        if self.llm_mode == "openai":
            required.update(
                LLM_API_KEY=self.llm_api_key.get_secret_value(), LLM_MODEL=self.llm_model
            )
            try:
                url = urlsplit(self.llm_base_url.get_secret_value())
                if (
                    not url.hostname
                    or url.username is not None
                    or url.query
                    or url.fragment
                    or url.port == 0
                    or any(c.isspace() for c in url.netloc)
                    or not (
                        url.scheme == "https"
                        or (
                            url.scheme == "http"
                            and url.hostname in {"localhost", "127.0.0.1", "::1"}
                        )
                    )
                ):
                    raise ValueError
            except ValueError:
                raise ValueError("invalid LLM_BASE_URL") from None
        if self.feishu_enabled:
            required.update(
                FEISHU_APP_ID=self.feishu_app_id.get_secret_value(),
                FEISHU_APP_SECRET=self.feishu_app_secret.get_secret_value(),
            )
            for entry in self.catalog.entries:
                chat = self.feishu_receivers.get(
                    entry.receiver,
                    self.feishu_chat_id if entry.receiver == DEFAULT_SERVICE.receiver else None,
                )
                if not chat:
                    raise ValueError("missing FEISHU_RECEIVERS")
                required[
                    "FEISHU_CHAT_ID"
                    if entry.receiver == DEFAULT_SERVICE.receiver
                    else f"FEISHU_RECEIVERS.{entry.receiver}"
                ] = chat.get_secret_value()
        for name, value in required.items():
            if not value or not all("!" <= c <= "~" for c in value):
                raise ValueError(f"invalid {name}")


class LocalSettings(Settings):
    model_config = SettingsConfigDict(env_file=".env")


def read_settings() -> Settings:
    try:
        return LocalSettings.model_validate({})
    except ValidationError as exc:
        fields = [str(e["loc"][0]).upper() if e["loc"] else e["msg"] for e in exc.errors()]
        raise SystemExit("配置错误：" + ", ".join(fields)) from None
