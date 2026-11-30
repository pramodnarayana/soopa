"""SFTP Connection Behavioral Aggregate Root (Partner SFTP Channel)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from seedwork.domain.aggregate import AggregateRoot
from seedwork.domain.exceptions import Result
from seedwork.domain.types import UNSET, UnsetType, resolve_unset
from seedwork.id_registry import SystemIdPrefix
from seedwork.utils import generate_id

from edi.domain.constants import EdiIdPrefix as DomainIdPrefix
from edi.domain.enums import EdiEventType
from edi.domain.events import ProvisioningEvent
from edi.domain.exceptions import EdiErrorCode, EdiPartnerError
from edi.domain.partner.enums import PartnerEnvironment

__all__ = ["SftpConnection"]


def _normalize_optional_secret(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    return value


@dataclass(kw_only=True, eq=False)
class SftpConnection(AggregateRoot):
    """Behavioral Aggregate Root governing an SFTP transport channel for a TradingPartner."""

    ID_PREFIX = DomainIdPrefix.EDI_SFTP_CONNECTION.value

    id: str
    tenant_id: str
    trading_partner_id: str
    name: str
    environment: PartnerEnvironment = PartnerEnvironment.PROD
    host: str
    port: int
    username: str
    active: bool
    created_at: datetime
    updated_at: datetime
    host_key: str | None = None
    inbound_remote_path: str | None = None
    outbound_remote_path: str | None = None
    password_encrypted: str | None = None
    credentials_vault_ref: str | None = None
    deleted_at: datetime | None = None

    @classmethod
    def create(
        cls,
        *,
        tenant_id: str,
        trading_partner_id: str,
        name: str,
        host: str,
        username: str,
        environment: PartnerEnvironment = PartnerEnvironment.PROD,
        port: int = 22,
        id: str | None = None,
        host_key: str | None = None,
        inbound_remote_path: str | None = None,
        outbound_remote_path: str | None = None,
        password_encrypted: str | None = None,
        credentials_vault_ref: str | None = None,
        active: bool = True,
        idempotency_key: str | None = None,
    ) -> Result[SftpConnection, EdiPartnerError]:
        """Create an SftpConnection aggregate enforcing partner FK, port, and XOR credential invariants."""
        if (
            not tenant_id.strip()
            or not trading_partner_id.strip()
            or not name.strip()
            or not host.strip()
            or not username.strip()
        ):
            return Result.fail(
                EdiPartnerError(
                    code=EdiErrorCode.VALIDATION_FAILED,
                    message="SFTP connection tenant_id, trading_partner_id, name, host, and username must be non-empty.",
                )
            )
        if port < 1 or port > 65535:
            return Result.fail(
                EdiPartnerError(
                    code=EdiErrorCode.VALIDATION_FAILED,
                    message="SFTP port must be between 1 and 65535.",
                    details={"port": port},
                )
            )

        normalized_password = _normalize_optional_secret(password_encrypted)
        normalized_vault_ref = _normalize_optional_secret(credentials_vault_ref)
        if not normalized_password and not normalized_vault_ref:
            return Result.fail(
                EdiPartnerError(
                    code=EdiErrorCode.VALIDATION_FAILED,
                    message="SFTP connection must have either a password or a credentials_vault_ref.",
                )
            )
        if normalized_password and normalized_vault_ref:
            return Result.fail(
                EdiPartnerError(
                    code=EdiErrorCode.VALIDATION_FAILED,
                    message="SFTP connection cannot have both a password and a credentials_vault_ref.",
                )
            )

        connection_id = id or cls.new_id()
        now = datetime.now(UTC)
        connection = cls(
            id=connection_id,
            tenant_id=tenant_id.strip(),
            trading_partner_id=trading_partner_id.strip(),
            name=name.strip(),
            environment=environment,
            host=host.strip(),
            port=port,
            username=username.strip(),
            host_key=host_key,
            inbound_remote_path=inbound_remote_path,
            outbound_remote_path=outbound_remote_path,
            password_encrypted=normalized_password,
            credentials_vault_ref=normalized_vault_ref,
            active=active,
            created_at=now,
            updated_at=now,
        )
        connection.add_domain_event(
            ProvisioningEvent(
                tenant_id=connection.tenant_id,
                event_type=EdiEventType.edi_sftp_connection_created,
                resource_id=connection_id,
                idempotency_key=idempotency_key or generate_id(SystemIdPrefix.IDEMPOTENCY),
            )
        )
        return Result.ok(connection)

    def _validate_updated_credentials(
        self,
        *,
        password_encrypted: str | UnsetType | None,
        credentials_vault_ref: str | UnsetType | None,
    ) -> Result[tuple[str | None, str | None], EdiPartnerError]:
        next_password = _normalize_optional_secret(
            resolve_unset(password_encrypted, self.password_encrypted)
        )
        next_vault_ref = _normalize_optional_secret(
            resolve_unset(credentials_vault_ref, self.credentials_vault_ref)
        )
        if not next_password and not next_vault_ref:
            return Result.fail(
                EdiPartnerError(
                    code=EdiErrorCode.VALIDATION_FAILED,
                    message="SFTP connection must have either a password or a credentials_vault_ref.",
                )
            )
        if next_password and next_vault_ref:
            return Result.fail(
                EdiPartnerError(
                    code=EdiErrorCode.VALIDATION_FAILED,
                    message="SFTP connection cannot have both a password and a credentials_vault_ref.",
                )
            )
        return Result.ok((next_password, next_vault_ref))

    def update(
        self,
        *,
        name: str | UnsetType = UNSET,
        environment: PartnerEnvironment | UnsetType = UNSET,
        host: str | UnsetType = UNSET,
        port: int | UnsetType = UNSET,
        username: str | UnsetType = UNSET,
        host_key: str | None | UnsetType = UNSET,
        inbound_remote_path: str | None | UnsetType = UNSET,
        outbound_remote_path: str | None | UnsetType = UNSET,
        password_encrypted: str | None | UnsetType = UNSET,
        credentials_vault_ref: str | None | UnsetType = UNSET,
        active: bool | UnsetType = UNSET,
        idempotency_key: str | None = None,
    ) -> Result[SftpConnection, EdiPartnerError]:
        """Update SFTP connection parameters while preserving port and XOR credential invariants."""
        next_name = resolve_unset(name, self.name)
        next_host = resolve_unset(host, self.host)
        next_username = resolve_unset(username, self.username)
        next_port = resolve_unset(port, self.port)

        if not next_name.strip() or not next_host.strip() or not next_username.strip():
            return Result.fail(
                EdiPartnerError(
                    code=EdiErrorCode.VALIDATION_FAILED,
                    message="SFTP connection name, host, and username must be non-empty.",
                )
            )
        if next_port < 1 or next_port > 65535:
            return Result.fail(
                EdiPartnerError(
                    code=EdiErrorCode.VALIDATION_FAILED,
                    message="SFTP port must be between 1 and 65535.",
                    details={"port": next_port},
                )
            )

        cred_res = self._validate_updated_credentials(
            password_encrypted=password_encrypted,
            credentials_vault_ref=credentials_vault_ref,
        )
        if cred_res.is_err:
            return Result.fail(cred_res.unwrap_err())
        next_password, next_vault_ref = cred_res.unwrap()

        self.name = next_name.strip()
        self.environment = resolve_unset(environment, self.environment)
        self.host = next_host.strip()
        self.port = next_port
        self.username = next_username.strip()
        if not isinstance(host_key, UnsetType):
            self.host_key = host_key
        if not isinstance(inbound_remote_path, UnsetType):
            self.inbound_remote_path = inbound_remote_path
        if not isinstance(outbound_remote_path, UnsetType):
            self.outbound_remote_path = outbound_remote_path
        self.password_encrypted = next_password
        self.credentials_vault_ref = next_vault_ref
        self.active = resolve_unset(active, self.active)
        self.updated_at = datetime.now(UTC)

        self.add_domain_event(
            ProvisioningEvent(
                tenant_id=self.tenant_id,
                event_type=EdiEventType.edi_sftp_connection_updated,
                resource_id=self.id,
                idempotency_key=idempotency_key or generate_id(SystemIdPrefix.IDEMPOTENCY),
            )
        )
        return Result.ok(self)

    def mark_deleted(self, idempotency_key: str | None = None) -> None:
        """Record soft-deletion state and provisioning event prior to persistence."""
        now = datetime.now(UTC)
        self.deleted_at = now
        self.active = False
        self.updated_at = now
        self.add_domain_event(
            ProvisioningEvent(
                tenant_id=self.tenant_id,
                event_type=EdiEventType.edi_sftp_connection_deleted,
                resource_id=self.id,
                idempotency_key=idempotency_key or generate_id(SystemIdPrefix.IDEMPOTENCY),
            )
        )
