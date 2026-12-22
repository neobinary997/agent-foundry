from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from agent_foundry.channels.mock_identity import DEVELOPMENT_ACCOUNTS, Account


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Login(Payload):
    account: Account


class Logout(Payload):
    """退出登录只接受空对象。"""


class CreateAgent(Payload):
    name: Annotated[str, Field(pattern=r"\S")]


class Traced(Payload):
    request_id: Annotated[str, Field(pattern="^[0-9a-f]{32}$")]


class Session(Traced):
    account: Account | None
    accounts: Annotated[
        tuple[Account, ...],
        Field(
            min_length=len(DEVELOPMENT_ACCOUNTS),
            max_length=len(DEVELOPMENT_ACCOUNTS),
            json_schema_extra={"uniqueItems": True},
        ),
    ]


class CreatedAgent(Traced):
    agent_id: Annotated[str, Field(min_length=1)]


class Error(Traced):
    error: Annotated[str, Field(min_length=1)]


class ChannelOption(Payload):
    instance_id: str
    name: str
    channel: str
    application_id: str


class ChannelDirectory(Traced):
    scope: str
    accounts: tuple[Account, ...]
    instances: tuple[ChannelOption, ...]


class MappingQuery(Payload):
    instance_id: Annotated[str, Field(pattern=r"^[a-zA-Z0-9_.:-]+$")]


class BindEmployee(MappingQuery):
    external_id: Annotated[str, Field(pattern=r"^\S+$", description="核实后的飞书 open_id")]
    account: Account


class SelectedMapping(MappingQuery):
    mapping_id: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class CorrectEmployee(SelectedMapping):
    account: Account


class EmployeeMapping(Payload):
    mapping_id: str
    external_id_hint: str
    account: Account


class MappingList(Traced):
    mappings: tuple[EmployeeMapping, ...]
