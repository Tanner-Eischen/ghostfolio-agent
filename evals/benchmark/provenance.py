"""Content provenance without embedding source code, credentials, or env values."""

import hashlib
import importlib.metadata
import platform
import subprocess
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source_manifest(root: Path = ROOT) -> dict[str, Any]:
    """Hash the working source, including uncommitted benchmark modules.

    Git revision alone cannot identify a dirty checkout. A narrow source inventory
    includes Python/JSON prompt/data changes and dependency declarations, while
    excluding generated reports, environment files, and runtime account data.
    """
    inventory = []
    for directory in (root / "src", root / "evals"):
        if not directory.is_dir():
            continue
        for path in directory.rglob("*"):
            relative = path.relative_to(root)
            if not path.is_file() or path.is_symlink() or path.suffix not in {".py", ".json"}:
                continue
            if any(part in {"results", "private", "__pycache__"} for part in relative.parts):
                continue
            inventory.append({"path": relative.as_posix(), "sha256": sha256_file(path)})
    for name in ("pyproject.toml", "requirements.txt", "requirements-dev.txt", "frontend/package-lock.json"):
        path = root / name
        if path.is_file():
            inventory.append({"path": name, "sha256": sha256_file(path)})
    inventory.sort(key=lambda row: row["path"])
    digest = hashlib.sha256("\n".join(f"{row['path']}:{row['sha256']}" for row in inventory).encode()).hexdigest()
    try:
        commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, timeout=5, check=True).stdout.strip()
        status = subprocess.run(["git", "status", "--porcelain", "--untracked-files=normal"], cwd=root, capture_output=True, text=True, timeout=5, check=True).stdout
        dirty: bool | None = bool(status.strip())
    except (OSError, subprocess.SubprocessError):
        commit, dirty = None, None
    packages = {}
    for name in ("langchain", "langchain-core", "langchain-openai", "langgraph", "openai", "pydantic"):
        try:
            packages[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            packages[name] = None
    return {"git_commit": commit, "git_dirty": dirty, "source_sha256": digest, "files": inventory,
            "python": platform.python_version(), "platform": platform.system(), "packages": packages}
