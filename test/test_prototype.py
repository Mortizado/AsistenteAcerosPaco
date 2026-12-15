"""Las comprobaciones obligatorias de ``prototype.selfcheck`` como pruebas unitarias.

    python -m unittest test.test_prototype -v
"""

import logging
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
logging.getLogger("transitions").setLevel(logging.WARNING)
logging.getLogger("paco").setLevel(logging.CRITICAL)

from prototype.config import load_config  # noqa: E402
from prototype.selfcheck import MANDATORY  # noqa: E402


class TestPrototype(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = load_config()
        cls._tmp = tempfile.TemporaryDirectory(prefix="paco_test_")
        cls.tmp = Path(cls._tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()


def _make(fn):
    def test(self):
        fn(self.cfg, self.tmp)
    return test


for _label, _fn in MANDATORY:
    setattr(TestPrototype, f"test_{_fn.__name__.removeprefix('check_')}", _make(_fn))


if __name__ == "__main__":
    unittest.main()
