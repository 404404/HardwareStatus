import pathlib
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import export_preview_images as export


class RCPreviewExportTests(unittest.TestCase):
    def test_rc_identity_is_explicit(self):
        self.assertIn("3.3.0-rc.1", export.ALLOWED_PREVIEW_VERSIONS)
        with self.assertRaises(export.ExportError):
            export.export_images(
                source_sha="a" * 40,
                catalog_revision="b" * 40,
                catalog_schema_version=2,
                catalog_sha256="c" * 64,
                output_dir=pathlib.Path("/unused"),
                product_version="3.3.0",
            )

    def test_rc_uses_full_revision_in_both_image_references(self):
        sha = "a" * 40
        seen = []
        def inspect(reference, **identity):
            seen.append((reference, identity))
            raise export.ExportError("stop before Docker export")
        with patch.object(export, "inspect_image", side_effect=inspect):
            with self.assertRaises(export.ExportError):
                export.export_images(
                    source_sha=sha,
                    catalog_revision="b" * 40,
                    catalog_schema_version=2,
                    catalog_sha256="c" * 64,
                    output_dir=pathlib.Path("/unused"),
                    product_version="3.3.0-rc.1",
                )
        self.assertEqual(seen[0][0], f"hardwarestatus-server:3.3.0-rc.1-{sha}")
        self.assertEqual(seen[0][1]["product_version"], "3.3.0-rc.1")


if __name__ == "__main__":
    unittest.main()
