"""Validate the actual Git archive before publishing or extracting a Railway bundle."""
import argparse
from pathlib import Path, PurePosixPath
import tarfile

BLOCKED_DIRS = {'.git', '.runtime', '.venv', 'venv', 'node_modules', 'handoffs', '__pycache__',
                '.pytest_cache', '.aws', '.ssh', 'backups'}
BLOCKED_SUFFIXES = ('.pem', '.key', '.p12', '.pfx', '.jks', '.kdbx', '.log', '.backup', '.dump',
                    '.zip', '.tar', '.tgz', '.gz', '.bz2', '.xz', '.zst', '.7z', '.rar', '.tbz2', '.txz',
                    '.pyc', '.pyo', '.pyd', '.ods', '.xltx', '.xltm')


def unsafe(part):
    return (part in BLOCKED_DIRS or part.startswith('.env') or part.endswith((' ', '.'))
            or '.xls' in part or '.sqlite' in part or part.endswith(BLOCKED_SUFFIXES))


def validate(archive):
    seen = set()
    for member in archive:
        path = PurePosixPath(member.name.casefold())
        if (not (member.isfile() or member.isdir()) or not path.parts or path.is_absolute()
                or '\\' in member.name or ':' in member.name or path in seen
                or any(unsafe(part) for part in path.parts)):
            raise ValueError(f'Unsafe deployment archive entry: {member.name!r}')
        seen.add(path)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    args = parser.parse_args()
    with tarfile.open(args.archive) as bundle:
        validate(bundle)
