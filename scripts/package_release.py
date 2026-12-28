"""Package reviewed source from a checkout without reading ignored files or Git metadata."""

import argparse
import hashlib
import subprocess
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_FILES = {
    ".dockerignore",
    ".env.example",
    ".gitattributes",
    ".gitignore",
    "README.md",
    "LICENSE",
    "Dockerfile",
    "Dockerfile.backend",
    "Dockerfile.frontend",
    "Dockerfile.generated-tool",
    "docker-compose.yml",
    "pyproject.toml",
    "requirements.txt",
    "requirements-dev.txt",
}
DIRECTORIES = {"src", "frontend", "evals", "scripts", "tests", "docs", ".github"}
EXCLUDED = {
    "private",
    "data-private",
    "results",
    "node_modules",
    "dist",
    "generated_tools",
    "__pycache__",
    "test-results",
    ".git",
    "vite.svg",
    ".env",
    ".env.local",
}


def release_files():
    raw = subprocess.check_output(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"], cwd=ROOT
    )
    for name in sorted(set(raw.decode().split("\0")) - {""}):
        path = ROOT / name
        parts = Path(name).parts
        if name not in APP_FILES and parts[0] not in DIRECTORIES:
            continue
        if set(parts) & EXCLUDED or name.startswith("evals/datasets/"):
            continue
        if path.is_symlink() or not path.resolve().is_relative_to(ROOT):
            raise ValueError("Unexpected source link")
        if not path.is_file():
            continue
        if (path.name.startswith(".env") and name != ".env.example") or path.suffix in {
            ".key",
            ".pem",
            ".sqlite",
            ".sqlite3",
            ".sqlite3-wal",
            ".sqlite3-shm",
            ".db",
            ".gguf",
            ".log",
            ".exe",
            ".dll",
        }:
            raise ValueError(f"Review unexpected file before packaging: {name}")
        yield name, path


def package(output):
    output.parent.mkdir(parents=True, exist_ok=True)
    prefix = output.stem + "/"
    with zipfile.ZipFile(output, "x", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for name, path in release_files():
            # zipfile's default 0600 leaves copied public assets unreadable by nginx.
            entry = zipfile.ZipInfo(prefix + name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(
                entry,
                path.read_bytes(),
                compress_type=zipfile.ZIP_DEFLATED,
            )
    with zipfile.ZipFile(output) as archive:
        assert archive.testzip() is None
        assert archive.getinfo(prefix + "frontend/public/mark.svg").external_attr >> 16 & 0o004
        for name in APP_FILES | {
            "frontend/package-lock.json",
            "src/verification/demo.py",
            "frontend/public/agent-lab.html",
            "docs/evaluations/rc4/records.zip",
            "docs/evaluations/rc5/records.zip",
            "docs/evaluations/rc5/summary.json",
            "src/agent/routing.py",
        }:
            assert prefix + name in archive.namelist(), name
        print(len(archive.namelist()), "source files")
    checksum = hashlib.sha256(output.read_bytes()).hexdigest()
    output.with_suffix(".zip.sha256").write_text(f"{checksum}  {output.name}\n", encoding="utf-8")
    print(checksum, output.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    package(parser.parse_args().output)
