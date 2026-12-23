"""Scan tracked text for high-confidence credentials without emitting matching content."""
import subprocess
from pathlib import PurePosixPath

PATTERNS = (
    r"-----BEGIN (RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----",
    r"(AKIA|ASIA)[A-Z0-9]{16}",
    r"gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{70,}",
    r"sk-(or-v1-|proj-)?[A-Za-z0-9_-]{40,}",
    r"xox[baprs]-[A-Za-z0-9-]{20,}",
    r"AIza[0-9A-Za-z_-]{35}",
)


def scan():
    # Reject accidentally staged workbooks even when a local ignore file is absent.
    files = subprocess.check_output(["git", "ls-files", "-z"]).decode("utf-8", "surrogateescape")
    for name in files.split("\0"):
        leaf = PurePosixPath(name).name.casefold()
        if ".xls" in leaf or leaf.endswith((".ods", ".xltm", ".xltx")):
            raise SystemExit(f"Tracked workbook requires removal: {name!r}")
    result = subprocess.run(["git", "grep", "--cached", "-IlzE", "-e", "|".join(PATTERNS), "--"],
                            capture_output=True)
    if result.returncode == 1:
        return
    result.check_returncode()
    for path in result.stdout.split(b"\0"):
        if path:
            print(f"Potential credential in {path!r}")
    raise SystemExit("Remove the credential and review rotation before release.")


if __name__ == "__main__":
    scan()
