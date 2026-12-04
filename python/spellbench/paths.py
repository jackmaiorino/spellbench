"""Filesystem link checks shared by the arena and its tools."""

import os
from pathlib import Path
import stat


def is_link(path: Path) -> bool:
    """Detect symlinks and junctions, including on Windows with Python 3.11."""
    if path.is_symlink():
        return True
    is_junction = getattr(path, "is_junction", None)
    if is_junction is not None:
        return is_junction()
    isjunction = getattr(os.path, "isjunction", None)
    if isjunction is not None:
        return isjunction(path)
    if os.name != "nt":
        return False
    try:
        info = os.lstat(path)
    except (FileNotFoundError, NotADirectoryError, ValueError):
        return False
    except OSError as exc:
        # Match pathlib's ignored Windows lookup errors.
        if getattr(exc, "winerror", None) in (21, 123, 1921):
            return False
        raise
    return (bool(info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
            and info.st_reparse_tag == stat.IO_REPARSE_TAG_MOUNT_POINT)
