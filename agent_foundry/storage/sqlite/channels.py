import sqlite3
from typing import TYPE_CHECKING
from uuid import UUID

from agent_foundry.framework.interfaces.channels import ChannelInstance

if TYPE_CHECKING:
    from .storage import _Transaction


CHANNEL_SCHEMA = {
    "channel_credentials": """
        CREATE TABLE channel_credentials (
            credential_ref TEXT PRIMARY KEY NOT NULL,
            ciphertext BLOB NOT NULL
        )
    """,
    "channel_instances": """
        CREATE TABLE channel_instances (
            instance_id TEXT PRIMARY KEY NOT NULL,
            scope TEXT NOT NULL,
            name TEXT NOT NULL,
            channel TEXT NOT NULL,
            application_id TEXT NOT NULL,
            method TEXT NOT NULL,
            credential_ref TEXT NOT NULL REFERENCES channel_credentials(credential_ref),
            revision INTEGER NOT NULL CHECK (revision > 0),
            enabled INTEGER NOT NULL CHECK (enabled IN (0, 1)),
            UNIQUE (channel, application_id)
        )
    """,
    "external_identity_bindings": """
        CREATE TABLE external_identity_bindings (
            instance_id TEXT NOT NULL REFERENCES channel_instances(instance_id),
            external_id TEXT NOT NULL,
            account TEXT NOT NULL,
            PRIMARY KEY (instance_id, external_id)
        )
    """,
}


def _instance(row: sqlite3.Row) -> ChannelInstance:
    return ChannelInstance(
        row["instance_id"],
        row["scope"],
        row["name"],
        row["channel"],
        row["application_id"],
        row["method"],
        UUID(row["credential_ref"]),
        row["revision"],
        bool(row["enabled"]),
    )


class SQLiteChannels:
    def __init__(self, transaction: "_Transaction") -> None:
        self._transaction = transaction

    def save_credential(self, ref: UUID, ciphertext: bytes) -> None:
        if not isinstance(ciphertext, bytes) or not ciphertext:
            raise ValueError("无效的凭据密文")
        try:
            self._transaction.connection.execute(
                "INSERT INTO channel_credentials (credential_ref, ciphertext) VALUES (?, ?)",
                (ref.hex, ciphertext),
            )
        except sqlite3.IntegrityError as error:
            raise ValueError("凭据引用重复") from error

    def get_credential(self, ref: UUID) -> bytes | None:
        row = self._transaction.connection.execute(
            "SELECT ciphertext FROM channel_credentials WHERE credential_ref = ?", (ref.hex,)
        ).fetchone()
        return row["ciphertext"] if row is not None else None

    def delete_credential(self, ref: UUID) -> None:
        try:
            self._transaction.connection.execute(
                "DELETE FROM channel_credentials WHERE credential_ref = ?", (ref.hex,)
            )
        except sqlite3.IntegrityError as error:
            raise ValueError("凭据仍在使用") from error

    def get_instance(self, scope: str, instance_id: str) -> ChannelInstance | None:
        row = self._transaction.connection.execute(
            "SELECT * FROM channel_instances WHERE scope = ? AND instance_id = ?",
            (scope, instance_id),
        ).fetchone()
        return _instance(row) if row is not None else None

    def list_instances(self, scope: str) -> tuple[ChannelInstance, ...]:
        rows = self._transaction.connection.execute(
            "SELECT * FROM channel_instances WHERE scope = ? ORDER BY rowid", (scope,)
        )
        return tuple(_instance(row) for row in rows)

    def enabled_instances(self) -> tuple[ChannelInstance, ...]:
        rows = self._transaction.connection.execute(
            "SELECT * FROM channel_instances WHERE enabled = 1 ORDER BY rowid"
        )
        return tuple(_instance(row) for row in rows)

    def find_application(self, channel: str, application_id: str) -> ChannelInstance | None:
        row = self._transaction.connection.execute(
            "SELECT * FROM channel_instances WHERE channel = ? AND application_id = ?",
            (channel, application_id),
        ).fetchone()
        return _instance(row) if row is not None else None

    def insert_instance(self, instance: ChannelInstance) -> None:
        if instance.enabled or instance.revision != 1:
            raise ValueError("初始实例必须停用且修订为 1")
        try:
            self._transaction.connection.execute(
                """INSERT INTO channel_instances
                (instance_id, scope, name, channel, application_id, method,
                credential_ref, revision, enabled) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    instance.instance_id,
                    instance.scope,
                    instance.name,
                    instance.channel,
                    instance.application_id,
                    instance.method,
                    instance.credential_ref.hex,
                    instance.revision,
                    instance.enabled,
                ),
            )
        except sqlite3.IntegrityError as error:
            raise ValueError("重复实例或凭据不存在") from error

    def _require_instance(self, scope: str, instance_id: str) -> ChannelInstance:
        instance = self.get_instance(scope, instance_id)
        if instance is None:
            raise LookupError("渠道实例不存在")
        return instance

    def update_instance(self, instance: ChannelInstance) -> None:
        instance.validate_update(self._require_instance(instance.scope, instance.instance_id))
        instance.resolve_target(self._transaction.agents)
        try:
            self._transaction.connection.execute(
                """UPDATE channel_instances SET name = ?, method = ?, credential_ref = ?,
                revision = ?, enabled = ? WHERE instance_id = ? AND scope = ?""",
                (
                    instance.name,
                    instance.method,
                    instance.credential_ref.hex,
                    instance.revision,
                    instance.enabled,
                    instance.instance_id,
                    instance.scope,
                ),
            )
        except sqlite3.IntegrityError as error:
            raise ValueError("凭据不存在") from error

    def list_mappings(self, scope: str, instance_id: str) -> tuple[tuple[str, str], ...]:
        self._require_instance(scope, instance_id)
        rows = self._transaction.connection.execute(
            """SELECT external_id, account FROM external_identity_bindings
            WHERE instance_id = ? ORDER BY rowid""",
            (instance_id,),
        )
        return tuple((row["external_id"], row["account"]) for row in rows)

    def get_mapping(self, scope: str, instance_id: str, external_id: str) -> str | None:
        self._require_instance(scope, instance_id)
        row = self._transaction.connection.execute(
            """SELECT account FROM external_identity_bindings
            WHERE instance_id = ? AND external_id = ?""",
            (instance_id, external_id),
        ).fetchone()
        return row["account"] if row is not None else None

    def change_mapping(
        self,
        scope: str,
        instance_id: str,
        external_id: str,
        *,
        expected: str | None,
        account: str | None,
    ) -> None:
        if self.get_mapping(scope, instance_id, external_id) != expected or (
            expected is None and account is None
        ):
            raise ValueError("映射冲突")
        if account is None:
            self._transaction.connection.execute(
                """DELETE FROM external_identity_bindings
                WHERE instance_id = ? AND external_id = ?""",
                (instance_id, external_id),
            )
        else:
            self._transaction.connection.execute(
                """INSERT INTO external_identity_bindings (instance_id, external_id, account)
                VALUES (?, ?, ?) ON CONFLICT (instance_id, external_id)
                DO UPDATE SET account = excluded.account""",
                (instance_id, external_id, account),
            )
