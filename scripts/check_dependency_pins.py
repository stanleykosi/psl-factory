"""Require one exact PEP 440 version per dependency in both install inputs."""
from pathlib import Path
import re
import sys

from packaging.requirements import InvalidRequirement, Requirement


ROOT = Path(__file__).resolve().parents[1]


def check_pins(path):
    count = 0
    errors = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = re.split(r"\s+#", line, maxsplit=1)[0].strip()
        if not line or line.startswith("#"):
            continue
        count += 1
        try:
            specs = list(Requirement(line).specifier)
        except InvalidRequirement:
            specs = []
        if len(specs) != 1 or specs[0].operator != "==" or "*" in specs[0].version:
            errors.append(f"{path.name}:{number}: expected an exact name==version pin")
    if not count:
        errors.append(f"{path.name}: no dependencies found")
    if not errors:
        print(f"{path.name}: {count} exact pins")
    return errors


if __name__ == "__main__":
    errors = check_pins(ROOT / "requirements.lock") + check_pins(ROOT / "requirements.deploy.txt")
    if errors:
        sys.exit("\n".join(errors))
