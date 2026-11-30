"""Architectural contract tests for Stateless EDI and UCP AWS Pulumi app stacks."""

from __future__ import annotations

from pathlib import Path

AWS_ROOT = Path(__file__).resolve().parents[1]


def test_edi_as2_stack_wires_dual_https_http_inbox_rules() -> None:
    """Verify edi/as2 stack forwards Prod (*.as2.<domain>) and Test (*.test.as2.<domain>) /inbox on HTTPS and HTTP."""
    as2_source = (AWS_ROOT / "apps" / "edi" / "as2" / "__main__.py").read_text(encoding="utf-8")
    assert (
        'main_alb_http_listener_arn = platform.require_output("main_alb_http_listener_arn")'
        in as2_source
    )
    assert 'as2_wildcard_domain = platform.require_output("as2_wildcard_domain")' in as2_source
    assert (
        'as2_test_wildcard_domain = pulumi.Output.concat("*.test.", as2_base_domain)' in as2_source
    )
    assert 'path_pattern="/inbox"' in as2_source
    assert "host_header=as2_host_headers" in as2_source
    assert "attach_listener_rule(" in as2_source
    assert '"/as2/*"' not in as2_source
    assert '"/inbox/test"' not in as2_source
    assert '"edi."' not in as2_source


def test_edi_as2_stack_injects_as2_base_domain_env_var() -> None:
    """Verify edi/as2 stack injects AS2_BASE_DOMAIN from platform and retires AS2_RECEIVE_URL."""
    as2_source = (AWS_ROOT / "apps" / "edi" / "as2" / "__main__.py").read_text(encoding="utf-8")
    assert 'as2_base_domain = platform.require_output("as2_base_domain")' in as2_source
    assert '"AS2_BASE_DOMAIN": args["as2_base_domain"]' in as2_source
    assert "AS2_RECEIVE_URL" not in as2_source


def test_api_stack_injects_as2_base_domain_env_var() -> None:
    """Verify unified-api stack injects AS2_BASE_DOMAIN from platform and retires AS2_RECEIVE_URL."""
    api_source = (AWS_ROOT / "apps" / "api" / "__main__.py").read_text(encoding="utf-8")
    assert 'as2_base_domain = platform.require_output("as2_base_domain")' in api_source
    assert '{"name": "AS2_BASE_DOMAIN", "value": args["as2_base_domain"]}' in api_source
    assert "AS2_RECEIVE_URL" not in api_source


def test_api_stack_grants_secrets_manager_access_for_sftp_credentials() -> None:
    """Verify unified-api IAM task policy permits both edi/as2_key/* and edi/credential/* secrets."""
    api_source = (AWS_ROOT / "apps" / "api" / "__main__.py").read_text(encoding="utf-8")
    assert '":secret:edi/as2_key/*"' in api_source
    assert '":secret:edi/credential/*"' in api_source


def test_ucp_workers_stack_grants_as2_key_management_for_edi_cp_worker() -> None:
    """Verify ucp-workers IAM policy permits edi-cp-jobs-worker to create/delete edi/as2_key/* secrets."""
    workers_source = (AWS_ROOT / "apps" / "ucp" / "workers" / "__main__.py").read_text(
        encoding="utf-8"
    )
    assert '"Sid": "EdiCpWorkerManageAs2Keys"' in workers_source
    assert '"secretsmanager:CreateSecret"' in workers_source
    assert '"secretsmanager:DeleteSecret"' in workers_source
    assert ":secret:edi/as2_key/*" in workers_source
