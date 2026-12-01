"""Architectural contract tests for Stateless EDI and UCP AWS Pulumi app stacks."""

from __future__ import annotations

import ast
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


def _is_secret_store_provider_factory(expr: ast.expr) -> bool:
    return (
        isinstance(expr, ast.Attribute)
        and isinstance(expr.value, ast.Name)
        and expr.value.id == "SecretStoreProvider"
        and expr.attr in {"from_settings", "get_secret_store"}
    )


def test_edi_composition_roots_namespace_secret_store_to_match_iam_prefix() -> None:
    """Verify every EDI SecretStoreProvider call scopes to EDI_CONFIG_APP_ID ('edi') matching IAM."""
    repo_root = AWS_ROOT.parents[2]
    edi_root = repo_root / "apps" / "edi"
    discovered_files: set[Path] = set()

    for py_file in edi_root.rglob("*.py"):
        if any(part in {"tests", "testing", ".venv"} for part in py_file.parts):
            continue
        source = py_file.read_text(encoding="utf-8")
        if "SecretStoreProvider" not in source:
            continue
        tree = ast.parse(source, filename=str(py_file))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            is_direct = _is_secret_store_provider_factory(node.func)
            is_di_provider = bool(node.args) and _is_secret_store_provider_factory(node.args[0])
            if not (is_direct or is_di_provider):
                continue
            discovered_files.add(py_file.relative_to(repo_root))
            ns_kw = next((kw for kw in node.keywords if kw.arg == "namespace"), None)
            assert (
                ns_kw is not None
                and isinstance(ns_kw.value, ast.Name)
                and ns_kw.value.id == "EDI_CONFIG_APP_ID"
            ), f"{py_file}:{node.lineno} must pass namespace=EDI_CONFIG_APP_ID"

    assert discovered_files == {
        Path("apps/edi/packages/edi/src/edi/bootstrap/container.py"),
        Path("apps/edi/apps/edi-cp-jobs-worker/src/edi_cp_jobs_worker/bootstrap/container.py"),
        Path("apps/edi/apps/edi-delivery-worker/src/edi_delivery_worker/data/main.py"),
        Path("apps/edi/apps/edi-as2-server/src/as2_server/dependencies.py"),
    }


def test_ecs_secrets_sidecar_runs_as_app_uid_1000() -> None:
    """Verify edi-secrets-sidecar runs as UID 1000 matching Dockerfile USER 1000 for 0o600 files."""
    sidecar_stacks = (
        AWS_ROOT / "apps" / "edi" / "as2" / "__main__.py",
        AWS_ROOT / "apps" / "edi" / "workers" / "__main__.py",
        AWS_ROOT / "apps" / "ucp" / "workers" / "__main__.py",
    )
    for stack_file in sidecar_stacks:
        source = stack_file.read_text(encoding="utf-8")
        assert '"user": "1000"' in source, (
            f"{stack_file} must run edi-secrets-sidecar as UID 1000 to read 0o600 mounted secrets"
        )
        assert '"user": "0"' not in source, (
            f"{stack_file} must not run edi-secrets-sidecar as root (UID 0)"
        )
