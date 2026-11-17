"""Shared file policy for repository reads and analysis.

This policy applies after authorization; repository attachment never grants
access to secrets, hidden files, or paths reached through symbolic links.
"""

from pathlib import Path

SENSITIVE_NAMES = {"secrets", "credentials", "tokens", "id_rsa", "id_ed25519"}
SENSITIVE_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".db", ".sqlite", ".sqlite3", ".env"}
MAX_FILE_BYTES = 2 * 1024 * 1024


def _resolve_repo_path(root: Path, relative_path: str) -> Path:
    """Validate an existing child path without trusting symlinks."""
    root = root.resolve(strict=True)
    relative = Path(relative_path)
    if relative.is_absolute() or relative.drive or not relative.parts:
        raise PermissionError("Only repository-relative file paths are allowed")
    for part in relative.parts:
        lower = part.lower()
        if part in {".", ".."} or part.startswith(".") or ":" in part:
            raise PermissionError("Hidden files and path traversal are not allowed")
        if lower in SENSITIVE_NAMES or lower.startswith(("secret", "credential")):
            raise PermissionError("Sensitive files are not available through repository access")
    candidate = root
    for part in relative.parts:
        candidate = candidate / part
        if candidate.is_symlink():
            raise PermissionError("Symbolic links are not available through repository access")
    resolved = candidate.resolve(strict=True)
    if not resolved.is_relative_to(root) or resolved.suffix.lower() in SENSITIVE_SUFFIXES:
        raise PermissionError("File is outside the repository or contains sensitive data")
    # Resolution can canonicalize aliases/junctions even without a symlink.
    for part in resolved.relative_to(root).parts:
        lower = part.lower()
        if (
            part.startswith(".")
            or lower in SENSITIVE_NAMES
            or lower.startswith(("secret", "credential"))
        ):
            raise PermissionError("Resolved path contains hidden or sensitive files")
    return resolved


def resolve_repo_file(root: Path, relative_path: str) -> Path:
    """Return an approved regular file, or raise PermissionError/FileNotFoundError."""
    resolved = _resolve_repo_path(root, relative_path)
    if not resolved.is_file():
        raise FileNotFoundError("Not a regular repository file")
    if resolved.stat().st_size > MAX_FILE_BYTES:
        raise PermissionError("Repository file exceeds the 2 MiB read limit")
    return resolved


def is_safe_repo_directory(root: Path, path: Path) -> bool:
    """Apply the same hidden-path and symlink restrictions to tree traversal."""
    try:
        return _resolve_repo_path(root, str(path.relative_to(root))).is_dir()
    except (OSError, ValueError):
        return False


def read_repo_text(root: Path, path: Path) -> str:
    """Read approved analysis input; inaccessible files contribute no content."""
    try:
        approved = resolve_repo_file(root, str(path.relative_to(root)))
        return approved.read_text(encoding="utf-8", errors="replace")
    except (OSError, ValueError):
        return ""


def is_safe_repo_file(root: Path, path: Path) -> bool:
    """Return whether an enumerated path satisfies the same read policy."""
    try:
        resolve_repo_file(root, str(path.relative_to(root)))
        return True
    except (OSError, ValueError):
        return False
