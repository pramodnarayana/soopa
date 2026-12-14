from collections.abc import Callable, Mapping
from typing import Annotated

from database.types import GlobalSession
from dependency_injector.wiring import Provide, inject
from fastapi import Depends, Request
from secret_store.ports.secret_store_port import SecretStorePort
from security.ports.cipher_port import CipherPort

from edi.application.use_cases.replay.stage_replay_processor import (
    EdiStageReplayProcessorPort,
    build_default_edi_stage_replay_processors,
)
from edi.bootstrap.container import Container
from edi.bootstrap.session import get_global_session
from edi.config.models import EdiApiSettings, get_edi_api_settings
from edi.domain.transaction.enums import ReplayCheckpoint
from edi.ports.outbound.as2_tester import AS2TesterPort
from edi.ports.outbound.certificate_generator_port import CertificateGeneratorPort
from edi.ports.outbound.certificate_inspector_port import CertificateInspectorPort
from edi.ports.outbound.edi_ast_codec_port import EdiAstCodecPort
from edi.ports.outbound.sftp_tester import SftpTesterPort
from edi.ports.outbound.tenant_repository import TenantRepositoryPort
from edi.ports.outbound.tenant_slug_resolver_port import TenantSlugResolverPort


@inject
def get_sftp_tester(
    sftp_tester: SftpTesterPort = Depends(Provide[Container.sftp_tester]),
) -> SftpTesterPort:
    """Returns the Paramiko-based SFTP connection tester."""
    return sftp_tester


@inject
def get_as2_tester(
    as2_tester: AS2TesterPort = Depends(Provide[Container.as2_tester]),
) -> AS2TesterPort:
    """Returns the httpx-based AS2 connection tester."""
    return as2_tester


@inject
def get_secret_store(
    vault_port: SecretStorePort = Depends(Provide[Container.vault_port]),
) -> SecretStorePort:
    return vault_port


@inject
def get_certificate_generator(
    certificate_generator: CertificateGeneratorPort = Depends(
        Provide[Container.certificate_generator]
    ),
) -> CertificateGeneratorPort:
    return certificate_generator


@inject
def get_certificate_inspector(
    certificate_inspector: CertificateInspectorPort = Depends(
        Provide[Container.certificate_inspector]
    ),
) -> CertificateInspectorPort:
    return certificate_inspector


@inject
def get_tenant_slug_resolver(
    tenant_slug_resolver: TenantSlugResolverPort = Depends(Provide[Container.tenant_slug_resolver]),
) -> TenantSlugResolverPort:
    return tenant_slug_resolver


@inject
def get_field_encryption(
    field_encryption: CipherPort = Depends(Provide[Container.field_encryption]),
) -> CipherPort:
    return field_encryption


@inject
def get_edi_ast_codec(
    edi_ast_codec: EdiAstCodecPort = Depends(Provide[Container.edi_ast_codec]),
) -> EdiAstCodecPort:
    return edi_ast_codec


@inject
def get_tenant_repo(
    session: Annotated[GlobalSession, Depends(get_global_session)],
    tenant_repo_factory: Callable[..., TenantRepositoryPort] = Depends(
        Provide[Container.tenant_repo.provider]
    ),
) -> TenantRepositoryPort:
    return tenant_repo_factory(session=session)


def get_edi_settings(request: Request) -> EdiApiSettings:
    """Returns injected EDI HTTP API settings from app state, container, or cached settings."""
    try:
        state_settings: EdiApiSettings | None = request.app.state.edi_settings
    except AttributeError:
        state_settings = None
    if state_settings is not None:
        return state_settings
    try:
        container: Container | None = request.app.state.edi_container
    except AttributeError:
        container = None
    if container is not None:
        settings: EdiApiSettings = container.api_settings()
        return settings
    return get_edi_api_settings()


def get_edi_stage_replay_processors() -> Mapping[ReplayCheckpoint, EdiStageReplayProcessorPort]:
    return build_default_edi_stage_replay_processors()
