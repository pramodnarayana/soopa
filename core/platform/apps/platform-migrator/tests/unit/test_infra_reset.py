"""Unit tests for local dev infra reset file-store cleanup guards."""

from __future__ import annotations

from pathlib import Path

import pytest
from infra_reset import reset_local_file_stores


def test_reset_local_file_stores_clears_only_dirs_under_local_state(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    local_root = tmp_path / ".local"
    secrets_dir = local_root / "secrets"
    storage_dir = local_root / "storage"
    (secrets_dir / "edi" / "as2_key").mkdir(parents=True)
    (secrets_dir / "edi" / "as2_key" / "sys_id_1").write_text("SECRET", encoding="utf-8")
    (storage_dir / "payloads").mkdir(parents=True)
    (storage_dir / "payloads" / "msg.dat").write_text("DATA", encoding="utf-8")

    monkeypatch.setenv("SECRETS_BACKEND", "file")
    monkeypatch.setenv("SECRETS_MOUNT_PATH", str(secrets_dir))
    monkeypatch.setenv("STORAGE_BACKEND", "file")
    monkeypatch.setenv("STORAGE_FILE_PATH", str(storage_dir))

    reset_local_file_stores(repo_root=tmp_path)

    assert secrets_dir.is_dir()
    assert list(secrets_dir.iterdir()) == []
    assert storage_dir.is_dir()
    assert list(storage_dir.iterdir()) == []


def test_reset_local_file_stores_refuses_paths_outside_local_state(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outside_dir = tmp_path / "important_dir"
    outside_dir.mkdir(parents=True)
    sentinel = outside_dir / "keep.txt"
    sentinel.write_text("KEEP", encoding="utf-8")

    monkeypatch.setenv("SECRETS_BACKEND", "file")
    monkeypatch.setenv("SECRETS_MOUNT_PATH", str(outside_dir))
    monkeypatch.setenv("STORAGE_BACKEND", "aws")
    monkeypatch.setenv("STORAGE_FILE_PATH", "")

    reset_local_file_stores(repo_root=tmp_path)

    assert sentinel.read_text(encoding="utf-8") == "KEEP"
