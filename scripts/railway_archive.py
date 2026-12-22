"""Validate the actual Git archive before publishing or extracting a Railway bundle."""
import argparse
from pathlib import Path, PurePosixPath
import tarfile

BLOCKED_DIRS = {'.git', '.runtime', '.venv', 'venv', 'node_modules', 'handoffs', '__pycache__', '.pytest_cache'}
BLOCKED_SUFFIXES = ('.pem', '.key', '.p12', '.pfx', '.log', '.backup', '.dump', '.zip', '.tar', '.tar.gz', '.pyc')


def validate(archive):
    for member in archive:
        path = PurePosixPath(member.name.casefold())
        if (not (member.isfile() or member.isdir()) or path.is_absolute() or '\\' in member.name
                or ':' in member.name or '..' in path.parts or BLOCKED_DIRS.intersection(path.parts)
                or any(part.startswith('.env') for part in path.parts)
                or '.xls' in path.name or '.sqlite' in path.name or path.name.endswith(BLOCKED_SUFFIXES)):
            raise ValueError(f'Unsafe deployment archive entry: {member.name!r}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    args = parser.parse_args()
    with tarfile.open(args.archive) as bundle:
        validate(bundle)
