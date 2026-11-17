"""Regression coverage for attachment boundaries and every file read path."""

import subprocess
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi import HTTPException

from src.repo.files import is_safe_repo_file, read_repo_text, resolve_repo_file
from src.repo.manager import RepoManager


def test_local_attachment_is_disabled_by_default(tmp_path):
    manager = RepoManager(tmp_path / "clones")
    with patch(
        "src.repo.manager.get_settings", return_value=SimpleNamespace(repo_allowed_roots="")
    ):
        assert not manager._validate_local_path(str(tmp_path))[0]


def test_local_attachment_requires_approved_actual_repository(tmp_path):
    approved = tmp_path / "approved"
    approved.mkdir()
    repository = approved / "repo"
    repository.mkdir()
    outsider = tmp_path / "outside"
    outsider.mkdir()
    (outsider / ".git").mkdir()
    manager = RepoManager(tmp_path / "clones")
    with patch(
        "src.repo.manager.get_settings",
        return_value=SimpleNamespace(repo_allowed_roots=str(approved)),
    ):
        assert not manager._validate_local_path(str(repository))[0]
        subprocess.run(["git", "init", str(repository)], check=True, capture_output=True)
        assert manager._validate_local_path(str(repository))[0]
        assert not manager._validate_local_path(str(outsider))[0]
        assert not manager._validate_local_path(str(tmp_path.anchor))[0]
    with patch(
        "src.repo.manager.get_settings",
        return_value=SimpleNamespace(repo_allowed_roots=tmp_path.anchor),
    ):
        assert not manager._validate_local_path(str(repository))[0]


@pytest.mark.parametrize(
    "name",
    [".env", ".git/config", "credentials.json", "secrets/api.json", "private.key", "data.sqlite"],
)
def test_secret_files_denied(tmp_path, name):
    file = tmp_path / name
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("PRIVATE_SENTINEL")
    with pytest.raises(PermissionError):
        resolve_repo_file(tmp_path, name)
    assert read_repo_text(tmp_path, file) == ""
    assert not is_safe_repo_file(tmp_path, file)


def test_safe_file_and_traversal(tmp_path):
    safe = tmp_path / "module.py"
    safe.write_text("public = 1")
    assert read_repo_text(tmp_path, safe) == "public = 1"
    for value in [str(safe), "../module.py", "module.py:stream"]:
        with pytest.raises(PermissionError):
            resolve_repo_file(tmp_path, value)


def test_symlink_cannot_bypass_read_policy(tmp_path):
    outside = tmp_path / "private.txt"
    outside.write_text("PRIVATE_SENTINEL")
    root = tmp_path / "repo"
    root.mkdir()
    try:
        (root / "public.py").symlink_to(outside)
    except OSError:
        pytest.skip("Host does not permit creating symlinks")
    assert read_repo_text(root, root / "public.py") == ""
    with pytest.raises(PermissionError):
        resolve_repo_file(root, "public.py")


async def test_file_endpoint_and_analysis_do_not_disclose_hidden_content(tmp_path):
    from src.api import routes

    (tmp_path / ".env").write_text("PRIVATE_SENTINEL")
    (tmp_path / "secrets.py").write_text('@app.get("/PRIVATE_SENTINEL")\ndef hidden(): pass')
    (tmp_path / "public.py").write_text('@app.get("/public")\ndef public(): pass')
    manager = SimpleNamespace(get_repo_path=lambda repo_id: tmp_path)
    with patch.object(routes, "get_repo_manager", return_value=manager):
        with pytest.raises(HTTPException) as error:
            await routes.get_repo_file_content("test", ".env")
        assert error.value.status_code == 403
        assert "public" in (await routes.get_repo_file_content("test", "public.py")).content
        points = await routes.get_injection_points("test", limit=10)
        assert [point.route_path for point in points.points] == ["/public"]
        tree = await routes.get_repo_files("test", max_depth=3)
        assert [node.name for node in tree.root.children] == ["public.py"]
