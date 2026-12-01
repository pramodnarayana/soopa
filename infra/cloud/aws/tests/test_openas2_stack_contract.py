"""Unit and contract tests for the OpenAS2 testing Pulumi stack configuration."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

AWS_ROOT = Path(__file__).resolve().parents[1]
OPENAS2_STACK_DIR = str(AWS_ROOT / "apps" / "openas2")
if OPENAS2_STACK_DIR not in sys.path:
    sys.path.insert(0, OPENAS2_STACK_DIR)

from config_validation import (
    derive_default_test_as2_id,
    validate_as2_id,
)


@pytest.mark.parametrize(
    ("raw_value", "expected"),
    [
        ("GREATLAKES_AS2", "GREATLAKES_AS2"),
        ("  FLOWWOLF_STAGING_AS2  ", "FLOWWOLF_STAGING_AS2"),
        ("TENANT-123", "TENANT-123"),
    ],
)
def test_validate_as2_id_accepts_safe_identifiers(raw_value: str, expected: str) -> None:
    assert validate_as2_id(raw_value) == expected


@pytest.mark.parametrize(
    "invalid_value",
    [
        "",
        "   ",
        "../evil",
        "BAD;rm -rf /",
        "BAD$(whoami)",
        "HAS SPACE",
        "_LEADING_UNDERSCORE",
        "A" * 65,
    ],
)
def test_validate_as2_id_rejects_unsafe_values(invalid_value: str) -> None:
    with pytest.raises(ValueError, match="Invalid OpenAS2 'test_as2_id'"):
        validate_as2_id(invalid_value)


@pytest.mark.parametrize(
    ("tenant_slug", "expected_as2_id"),
    [
        ("greatlakes", "GREATLAKES_AS2"),
        ("staging-test", "STAGING_TEST_AS2"),
    ],
)
def test_derive_default_test_as2_id_normalizes_tenant_slug(
    tenant_slug: str, expected_as2_id: str
) -> None:
    assert derive_default_test_as2_id(tenant_slug) == expected_as2_id


def test_openas2_stack_validates_explicit_test_as2_id_config() -> None:
    openas2_source = (AWS_ROOT / "apps" / "openas2" / "__main__.py").read_text(encoding="utf-8")
    assert "raw_test_as2_id is None" in openas2_source
    assert "validate_as2_id(raw_test_as2_id" in openas2_source
    assert "derive_default_test_as2_id(test_tenant_slug)" in openas2_source


def test_openas2_stack_mounts_shared_outbox_path() -> None:
    openas2_source = (AWS_ROOT / "apps" / "openas2" / "__main__.py").read_text(encoding="utf-8")
    assert 'outbox_root_path = "/opt/openas2/data/outbox"' in openas2_source
    assert openas2_source.count('"containerPath": outbox_root_path') == 2


def test_openas2_stack_creates_station_s3_folders_and_preserves_markers() -> None:
    openas2_source = (AWS_ROOT / "apps" / "openas2" / "__main__.py").read_text(encoding="utf-8")
    assert "aws.s3.BucketObjectv2(" in openas2_source
    assert 'key=f"{station_id}/"' in openas2_source
    assert "object_size_greater_than=1" in openas2_source
    assert "!ends_with(Key, '/')" in openas2_source
    assert "2>/dev/null" not in openas2_source


def test_openas2_stack_grants_least_privilege_s3_and_sidecar_logging() -> None:
    openas2_source = (AWS_ROOT / "apps" / "openas2" / "__main__.py").read_text(encoding="utf-8")
    assert "s3:ListBucket" in openas2_source
    assert "s3:GetObject" in openas2_source
    assert "s3:DeleteObject" in openas2_source
    assert "bucket_arns=" not in openas2_source
    assert 'stream_prefix="s3-poller"' in openas2_source


def test_openas2_stack_injects_tenant_agnostic_as2_urls() -> None:
    openas2_source = (AWS_ROOT / "apps" / "openas2" / "__main__.py").read_text(encoding="utf-8")
    assert '{"name": "FLOWWOLF_AS2_URL", "value": flowwolf_as2_url}' in openas2_source
    assert '{"name": "FLOWWOLF_TEST_AS2_URL", "value": flowwolf_test_as2_url}' in openas2_source
    assert '".test.as2.", staging_domain, "/inbox"' in openas2_source
    assert "GREATLAKES_AS2_URL" not in openas2_source
