"""Validate exact production pins and optionally compare a clean image's pip freeze."""
import argparse
from pathlib import Path
import re
import sys

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name

ROOT = Path(__file__).resolve().parents[1]


def check_pins(path, pins=None):
    pins = {} if pins is None else pins
    count = 0
    errors = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = re.split(r"\s+#", line, maxsplit=1)[0].strip()
        if not line or line.startswith("#"):
            continue
        count += 1
        try:
            req = Requirement(line)
            specs = list(req.specifier)
        except InvalidRequirement:
            specs = []
        if (len(specs) != 1 or specs[0].operator != "==" or "*" in specs[0].version
                or req.marker or req.extras):
            errors.append(f"{path.name}:{number}: expected an exact name==version pin")
            continue
        name = canonicalize_name(req.name)
        if name in pins:
            errors.append(f"{path.name}:{number}: duplicate pin for {name}")
        pins[name] = specs[0].version
    if not count:
        errors.append(f"{path.name}: no dependencies found")
    if not errors:
        print(f"{path.name}: {count} exact pins")
    return errors


def check_inventory(path, pins):
    installed = {}
    errors = check_pins(path, installed)
    for name in sorted(set(pins) | set(installed)):
        if pins.get(name) != installed.get(name):
            errors.append(f"{name}: pinned {pins.get(name)}, installed {installed.get(name)}")
    return errors


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory", type=Path)
    args = parser.parse_args()
    pins = {}
    errors = check_pins(ROOT / "requirements.lock", pins) + check_pins(ROOT / "requirements.deploy.txt", pins)
    if args.inventory:
        errors.extend(check_inventory(args.inventory, pins))
    if errors:
        sys.exit("\n".join(errors))
