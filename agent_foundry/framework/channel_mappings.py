from collections.abc import Callable

from agent_foundry.framework.audit import AuditAction
from agent_foundry.framework.authorization import CallContext
from agent_foundry.framework.authorization.grants import valid_identifier
from agent_foundry.framework.channel_operations import manage_channel
from agent_foundry.framework.interfaces.storage import Storage, Transaction


class ChannelMappings:
    def __init__(self, storage: Storage, employee_exists: Callable[[str, str], bool]) -> None:
        self._storage = storage
        self._employee_exists = employee_exists

    def _instance(self, tx: Transaction, context: CallContext, instance_id: str) -> None:
        if not valid_identifier(instance_id):
            raise ValueError("实例标识无效")
        if tx.channels.get_instance(context.scope, instance_id) is None:
            raise LookupError("实例不存在")

    def _validate_external(self, external_id: str) -> None:
        if not CallContext.valid_identity_field(external_id):
            raise ValueError("外部用户标识无效")

    def _validate_account(self, context: CallContext, account: str) -> None:
        if not CallContext.valid_identity_field(account) or not self._employee_exists(
            context.scope, account
        ):
            raise ValueError("员工不存在或不属于当前范围")

    def list(self, context: CallContext, instance_id: str) -> tuple[tuple[str, str], ...]:
        def operation(tx: Transaction) -> tuple[tuple[str, str], ...]:
            self._instance(tx, context, instance_id)
            return tx.channels.list_mappings(context.scope, instance_id)

        return manage_channel(
            self._storage, context, AuditAction.MAPPING_READ, instance_id, operation
        )

    def bind(self, context: CallContext, instance_id: str, external_id: str, account: str) -> None:
        def operation(tx: Transaction) -> None:
            self._instance(tx, context, instance_id)
            self._validate_external(external_id)
            self._validate_account(context, account)
            tx.channels.change_mapping(
                context.scope, instance_id, external_id, expected=None, account=account
            )

        manage_channel(self._storage, context, AuditAction.MAPPING_BIND, instance_id, operation)

    def change(
        self, context: CallContext, instance_id: str, external_id: str, expected: str, account: str
    ) -> None:
        def operation(tx: Transaction) -> None:
            self._instance(tx, context, instance_id)
            self._validate_external(external_id)
            self._validate_account(context, expected)
            self._validate_account(context, account)
            tx.channels.change_mapping(
                context.scope, instance_id, external_id, expected=expected, account=account
            )

        manage_channel(self._storage, context, AuditAction.MAPPING_CHANGE, instance_id, operation)

    def update_selected(
        self,
        context: CallContext,
        instance_id: str,
        matches: Callable[[str, str], bool],
        account: str | None,
    ) -> None:
        """在同一事务内核对所选行及原员工，再更正或解除映射。"""

        def operation(tx: Transaction) -> None:
            self._instance(tx, context, instance_id)
            if account is not None:
                self._validate_account(context, account)
            for external_id, current in tx.channels.list_mappings(context.scope, instance_id):
                if matches(external_id, current):
                    tx.channels.change_mapping(
                        context.scope, instance_id, external_id, expected=current, account=account
                    )
                    return
            raise ValueError("映射不存在或已变更")

        action = AuditAction.MAPPING_UNBIND if account is None else AuditAction.MAPPING_CHANGE
        manage_channel(self._storage, context, action, instance_id, operation)

    def unbind(self, context: CallContext, instance_id: str, external_id: str) -> None:
        def operation(tx: Transaction) -> None:
            self._instance(tx, context, instance_id)
            self._validate_external(external_id)
            account = tx.channels.get_mapping(context.scope, instance_id, external_id)
            if account is None:
                raise ValueError("映射不存在")
            tx.channels.change_mapping(
                context.scope, instance_id, external_id, expected=account, account=None
            )

        manage_channel(self._storage, context, AuditAction.MAPPING_UNBIND, instance_id, operation)
