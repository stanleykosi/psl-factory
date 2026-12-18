"""Run all migrations with Django's swappable-model cache local to the live registry."""
from functools import cache
import gc
import os
from pathlib import Path
import runpy
import sys

from django.apps import apps


def main():
    if (os.getenv("GITHUB_ACTIONS") != "true" or os.getenv("PGDATABASE") != "test_fresh"
            or os.getenv("PGHOST") != "/tmp/psl-pg" or os.getenv("PSL_ENV") != "development"):
        raise RuntimeError("Expected the isolated fresh-install CI database")
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root))
    original = type(apps).get_swappable_settings_name
    names = set()

    # Django 5.2 caches this method on the class. Clearing a historical
    # StateApps then evicts the unrelated global registry's cache as well.
    # Use exactly the same function and cache semantics on this instance.
    # apps.clear_cache() still calls lookup.cache_clear() on any live change.
    @cache
    def lookup(to_string):
        names.add(to_string)
        return original.__wrapped__(apps, to_string)

    gc.set_threshold(50000)
    if hasattr(original, "__wrapped__"):
        apps.get_swappable_settings_name = lookup
    try:
        runpy.run_path(str(root / "manage.py"), run_name="__main__")
        for name in names:
            if lookup(name) != original.__wrapped__(apps, name):
                raise RuntimeError(f"Django swappable model lookup disagrees for {name}")
        print(f"Verified {len(names)} swappable model lookups against Django.")
    finally:
        if hasattr(original, "__wrapped__"):
            del apps.get_swappable_settings_name


if __name__ == "__main__":
    main()
