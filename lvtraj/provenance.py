"""What produced a result: version, commit and libraries."""
import platform
import subprocess
from importlib.metadata import version
from pathlib import Path

from . import __version__

PACKAGE = Path(__file__).resolve().parent
LIBRARIES = ("casadi", "numpy", "scipy")


def _git(*arguments):
    """Output of a Git command in the package folder, or None when Git or a repository is missing."""
    try:
        result = subprocess.run(["git", "-C", str(PACKAGE), *arguments], capture_output=True, text=True, check=False)
    except FileNotFoundError:
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def collect():
    """The commit is None when the package does not run from its own repository, such as after installation."""
    top_level = _git("rev-parse", "--show-toplevel")
    in_own_repository = top_level is not None and Path(top_level).resolve() == PACKAGE.parent
    return {
        "lvtraj_version": __version__,
        "git_commit": _git("rev-parse", "HEAD") if in_own_repository else None,
        "git_modified": bool(_git("status", "--porcelain", "--", ".", "../pyproject.toml", "../uv.lock"))
        if in_own_repository else None,
        "python": platform.python_version(),
        "libraries": {library: version(library) for library in LIBRARIES},
    }
