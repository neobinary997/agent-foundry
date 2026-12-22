from typing import TYPE_CHECKING

from agent_foundry.framework.interfaces.resources import ProviderConfig, ProviderRevision

if TYPE_CHECKING:
    from .storage import _Transaction


RESOURCE_SCHEMA = {
    "resources": """
        CREATE TABLE resources (
            resource_id TEXT PRIMARY KEY NOT NULL,
            scope TEXT NOT NULL,
            kind TEXT NOT NULL,
            name TEXT NOT NULL,
            enabled INTEGER NOT NULL CHECK (enabled IN (0, 1))
        )
    """,
    "resource_versions": """
        CREATE TABLE resource_versions (
            resource_id TEXT NOT NULL REFERENCES resources(resource_id),
            revision INTEGER NOT NULL CHECK (revision > 0),
            name TEXT NOT NULL,
            protocol TEXT NOT NULL,
            model TEXT NOT NULL,
            endpoint TEXT NOT NULL,
            credential_ref TEXT NOT NULL,
            digest TEXT NOT NULL,
            PRIMARY KEY (resource_id, revision)
        )
    """,
}


class SQLiteResources:
    def __init__(self, transaction: "_Transaction") -> None:
        self._transaction = transaction

    def list_providers(self, scope: str) -> tuple[ProviderRevision, ...]:
        rows = self._transaction.connection.execute(
            """
            SELECT v.resource_id, v.revision FROM resource_versions v
            JOIN resources r USING (resource_id)
            WHERE r.scope = ? AND r.kind = 'provider'
            ORDER BY v.resource_id, v.revision
            """,
            (scope,),
        ).fetchall()
        providers = []
        for row in rows:
            provider = self._read(scope, row["resource_id"], row["revision"])
            if provider is not None:
                providers.append(provider)
        return tuple(providers)

    def get_provider(self, scope: str, resource_id: str, revision: int) -> ProviderRevision | None:
        return self._read(scope, resource_id, revision)

    def latest_provider(self, scope: str, resource_id: str) -> ProviderRevision | None:
        return self._read(scope, resource_id, None)

    def _read(self, scope: str, resource_id: str, revision: int | None) -> ProviderRevision | None:
        connection = self._transaction.connection
        if revision is not None and not 1 <= revision < 2**63:
            return None
        row = connection.execute(
            """
            SELECT v.*, r.enabled FROM resource_versions v
            JOIN resources r USING (resource_id)
            WHERE r.scope = ? AND r.resource_id = ? AND r.kind = 'provider'
                AND (? IS NULL OR v.revision = ?)
            ORDER BY v.revision DESC LIMIT 1
            """,
            (scope, resource_id, revision, revision),
        ).fetchone()
        if row is None:
            return None
        return ProviderRevision(
            scope=scope,
            resource_id=resource_id,
            revision=row["revision"],
            name=row["name"],
            config=ProviderConfig(
                row["protocol"], row["model"], row["endpoint"], row["credential_ref"]
            ),
            digest=row["digest"],
            enabled=bool(row["enabled"]),
        )

    def append_provider(self, provider: ProviderRevision) -> None:
        connection = self._transaction.connection
        resource_id = provider.resource_id
        current = connection.execute(
            """
            SELECT r.scope, r.kind, MAX(v.revision) AS revision FROM resources r
            JOIN resource_versions v USING (resource_id)
            WHERE r.resource_id = ? GROUP BY r.resource_id
            """,
            (resource_id,),
        ).fetchone()
        if current and (current["scope"] != provider.scope or current["kind"] != "provider"):
            raise PermissionError("资源不属于当前范围")
        if provider.revision != (current["revision"] + 1 if current else 1):
            raise ValueError("资源修订不连续")
        if current is None:
            connection.execute(
                """
                INSERT INTO resources (resource_id, scope, kind, name, enabled)
                VALUES (?, ?, 'provider', ?, ?)
                """,
                (resource_id, provider.scope, provider.name, provider.enabled),
            )
        else:
            connection.execute(
                "UPDATE resources SET name = ? WHERE resource_id = ?", (provider.name, resource_id)
            )
        config = provider.config
        connection.execute(
            """
            INSERT INTO resource_versions (
                resource_id, revision, name, protocol, model, endpoint, credential_ref, digest
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                resource_id,
                provider.revision,
                provider.name,
                config.protocol,
                config.model,
                config.endpoint,
                config.credential_ref,
                provider.digest,
            ),
        )
