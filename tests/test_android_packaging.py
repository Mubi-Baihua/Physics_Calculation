"""Android APK packaging regression tests."""

from __future__ import annotations

import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packaging"))
from shrink_apk import _materialize_apk  # noqa: E402


class AndroidPackagingTests(unittest.TestCase):
    def test_resources_table_is_stored_while_other_files_are_compressed(self) -> None:
        with tempfile.TemporaryDirectory() as work:
            source = Path(work) / "source.apk"
            with zipfile.ZipFile(source, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("resources.arsc", b"resource-table")
                archive.writestr("assets/data.txt", b"compressible-data")

            rebuilt_path = _materialize_apk(str(source), work)
            with zipfile.ZipFile(rebuilt_path) as rebuilt:
                self.assertEqual(
                    rebuilt.getinfo("resources.arsc").compress_type,
                    zipfile.ZIP_STORED,
                )
                self.assertEqual(
                    rebuilt.getinfo("assets/data.txt").compress_type,
                    zipfile.ZIP_DEFLATED,
                )


if __name__ == "__main__":
    unittest.main()
