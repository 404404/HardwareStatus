from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
SCRIPT = ROOT / "scripts" / "qualify_nginx_derived.py"
SPEC = importlib.util.spec_from_file_location("qualify_nginx_derived", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


class NginxDerivedQualificationTests(unittest.TestCase):
    def test_base_identity_and_package_floors_are_fixed(self) -> None:
        self.assertEqual(MODULE.BASE_INDEX_DIGEST, "sha256:e9eaa7298465eab06d618c51556fdcf3fb5061f9ff40bd28ee898fbd7ee7f900")
        self.assertEqual(MODULE.PLATFORM, "linux/amd64")
        self.assertEqual(MODULE.PACKAGE_FLOORS, {
            "busybox": "1.37.0-r32", "busybox-binsh": "1.37.0-r32", "ssl_client": "1.37.0-r32",
            "libcrypto3": "3.5.10-r0", "libssl3": "3.5.10-r0",
        })

    def test_local_tag_contract_rejects_arbitrary_references(self) -> None:
        self.assertRegex("hardwarestatus-nginx-qualified:47590000000-1", MODULE.IMAGE_RE)
        self.assertIsNone(MODULE.IMAGE_RE.fullmatch("docker.io/library/nginx:latest"))
        self.assertIsNone(MODULE.IMAGE_RE.fullmatch("hardwarestatus-nginx-qualified:bad"))

    def test_archive_config_parser_is_present(self) -> None:
        self.assertTrue(callable(MODULE._archive_config_digest))

    def test_dockerfile_pins_base_and_stable_repository_constraints(self) -> None:
        dockerfile = (ROOT / "packaging" / "nginx-derived" / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("FROM docker.io/library/nginx@" + MODULE.BASE_INDEX_DIGEST, dockerfile)
        self.assertIn('segment[5] != "v3.24"', dockerfile)
        self.assertIn('segment[6] != "main"', dockerfile)
        self.assertIn('segment[6] != "community"', dockerfile)
        self.assertNotIn("edge", dockerfile)
        for package, version in MODULE.PACKAGE_FLOORS.items():
            self.assertIn("'" + package + ">=" + version + "'", dockerfile)

    def test_archive_config_parser_hashes_the_embedded_config_blob(self) -> None:
        import hashlib
        import io
        import json
        import tarfile
        import tempfile

        config = b'{"architecture":"amd64","os":"linux"}\n'
        config_name = "config.json"
        with tempfile.TemporaryDirectory() as temporary:
            archive_path = Path(temporary) / "image.tar"
            manifest = [{"Config": config_name, "RepoTags": ["hardwarestatus-nginx-qualified:1-1"]}]
            with tarfile.open(archive_path, "w") as archive:
                for name, payload in (("manifest.json", json.dumps(manifest).encode()), (config_name, config)):
                    info = tarfile.TarInfo(name)
                    info.size = len(payload)
                    archive.addfile(info, io.BytesIO(payload))
            digest, tags = MODULE._archive_config_digest(archive_path)
        self.assertEqual(digest, "sha256:" + hashlib.sha256(config).hexdigest())
        self.assertEqual(tags, ["hardwarestatus-nginx-qualified:1-1"])

    def test_workflow_has_read_only_permissions_and_no_registry_publish(self) -> None:
        workflow = (ROOT / ".github" / "workflows" / "build-qualified-nginx.yml").read_text(encoding="utf-8")
        self.assertIn("permissions:\n  contents: read", workflow)
        self.assertNotIn("packages: write", workflow)
        self.assertNotIn("docker push", workflow)
        self.assertIn("if: always()", workflow)
        self.assertIn("actions/upload-artifact@b7c566a772e6b6bfb58ed0dc250532a479d7789f", workflow)


if __name__ == "__main__":
    unittest.main()
