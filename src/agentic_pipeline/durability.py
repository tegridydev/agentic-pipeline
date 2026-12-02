"""Durability helpers; never replace an existing export to emulate hardlinks."""
import os
import errno
from pathlib import Path


def sync_directory(path: Path) -> None:
    if os.name != 'posix':
        return
    fd = os.open(path, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))
    try:
        try:
            os.fsync(fd)
        except OSError as exc:
            if exc.errno not in (errno.EINVAL, errno.ENOTSUP, errno.EBADF):
                raise
            # Some filesystems cannot synchronise directory metadata.
    finally:
        os.close(fd)


def publish_new(source: Path, destination: Path) -> None:
    """Publish a complete same-directory file without replacing a destination."""
    import sys
    source, destination = Path(source), Path(destination)
    if source.parent != destination.parent:
        raise ValueError('Atomic publication requires the same directory')
    try:
        os.link(source, destination)
    except OSError as exc:
        if exc.errno not in {errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS, errno.EXDEV}:
            raise
        if os.name == 'nt':
            os.rename(source, destination)
        elif sys.platform.startswith('linux') or sys.platform == 'darwin':
            import ctypes
            libc = ctypes.CDLL(None, use_errno=True)
            if sys.platform.startswith('linux'):
                rename = getattr(libc, 'renameat2', None)
                args = (-100, os.fsencode(source), -100, os.fsencode(destination), 1)
                types = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
            else:
                rename = getattr(libc, 'renamex_np', None)
                args = (os.fsencode(source), os.fsencode(destination), 4)
                types = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
            if rename is None:
                raise OSError(errno.ENOTSUP, 'Filesystem requires atomic no-replace publication') from None
            rename.argtypes = types
            rename.restype = ctypes.c_int
            if rename(*args):
                code = ctypes.get_errno()
                raise OSError(code, os.strerror(code), str(destination))
        else:
            raise OSError(errno.ENOTSUP, 'Filesystem requires atomic no-replace publication') from None
    else:
        source.unlink()
    sync_directory(destination.parent)
