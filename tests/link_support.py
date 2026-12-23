import os
import unittest


def symlink(path, target, **kwargs):
    try:
        path.symlink_to(target, **kwargs)
    except (OSError, NotImplementedError) as exc:
        if os.name == "nt":
            raise unittest.SkipTest(f"Enlaces simbólicos no disponibles: {exc}") from exc
        raise
