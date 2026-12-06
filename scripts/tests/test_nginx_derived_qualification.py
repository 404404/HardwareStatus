from __future__ import annotations

import importlib.util
import gzip
import hashlib
import io
import json
import sys
import tarfile
import unittest
from pathlib import Path
from unittest import mock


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

    def _write_image_archive(
        self,
        archive_path: Path,
        *,
        image: str = "hardwarestatus-nginx-qualified:123-1",
        tags: list[str] | None = None,
        os_name: str = "linux",
        architecture: str = "amd64",
        inspect_config: dict | None = None,
        inspect_diff_ids: list[str] | None = None,
        corrupt_layer: bool = False,
        classic_layout: bool = False,
    ) -> tuple[dict, str, str]:
        layer_bytes = b"synthetic rootfs layer contents\n"
        diff_id = "sha256:" + hashlib.sha256(layer_bytes).hexdigest()
        layer_payload = layer_bytes if classic_layout else gzip.compress(layer_bytes, mtime=0)
        if corrupt_layer:
            layer_payload += b"corruption"
        layer_blob_digest = hashlib.sha256(layer_payload).hexdigest()
        layer_path = "layer/layer.tar" if classic_layout else "blobs/sha256/" + layer_blob_digest
        labels = {
            "org.opencontainers.image.revision": "a" * 40,
            "org.opencontainers.image.base.digest": MODULE.BASE_INDEX_DIGEST,
            "org.opencontainers.image.platform": MODULE.PLATFORM,
        }
        image_config = inspect_config or {"Env": ["PATH=/usr/bin"], "Labels": labels}
        config = {
            "architecture": architecture,
            "os": os_name,
            "config": image_config,
            "rootfs": {"type": "layers", "diff_ids": [diff_id]},
            "history": [{"created_by": "fixture"}],
        }
        config_bytes = json.dumps(config, sort_keys=True, separators=(",", ":")).encode("utf-8")
        config_digest = hashlib.sha256(config_bytes).hexdigest()
        config_path = config_digest + ".json" if classic_layout else "blobs/sha256/" + config_digest
        manifest = [{"Config": config_path, "RepoTags": tags or [image], "Layers": [layer_path]}]
        manifest_bytes = json.dumps(manifest, separators=(",", ":")).encode("utf-8")
        with tarfile.open(archive_path, "w") as archive:
            for name, payload in (
                ("manifest.json", manifest_bytes),
                (config_path, config_bytes),
                (layer_path, layer_payload),
            ):
                info = tarfile.TarInfo(name)
                info.size = len(payload)
                archive.addfile(info, io.BytesIO(payload))
        inspected = {
            "config": image_config,
            "rootfs_diff_ids": inspect_diff_ids or [diff_id],
            "revision": "a" * 40,
            "base_index_digest": MODULE.BASE_INDEX_DIGEST,
        }
        manifest_digest = "sha256:" + hashlib.sha256(b"synthetic OCI manifest").hexdigest()
        return inspected, "sha256:" + config_digest, manifest_digest

    def test_archive_identity_matches_config_platform_rootfs_and_tag(self) -> None:
        import tempfile

        image = "hardwarestatus-nginx-qualified:123-1"
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "image.tar"
            inspected, config_digest, manifest_digest = self._write_image_archive(path, image=image)
            result = MODULE._archive_image_identity(path, image, inspected)
        self.assertEqual(result["docker_save_config_digest"], config_digest)
        self.assertEqual(result["docker_save_repo_tags"], [image])
        self.assertEqual(result["platform"], "linux/amd64")
        self.assertTrue(result["config_matches_inspected_image"])
        self.assertTrue(result["rootfs_matches_inspected_image"])
        self.assertNotEqual(config_digest, manifest_digest)

    def test_containerd_store_manifest_id_is_not_mistaken_for_config_digest(self) -> None:
        import tempfile

        image = "hardwarestatus-nginx-qualified:123-1"
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "image.tar"
            inspected, config_digest, manifest_digest = self._write_image_archive(path, image=image)
            archive_identity = MODULE._archive_image_identity(path, image, inspected)
        inspected.update(docker_inspect_id=manifest_digest, build_manifest_digest=manifest_digest)
        self.assertNotEqual(manifest_digest, config_digest)
        self.assertEqual(MODULE._docker_store_identity_mode(inspected, archive_identity), "manifest-digest")

    def test_classic_store_config_id_is_supported(self) -> None:
        import tempfile

        image = "hardwarestatus-nginx-qualified:123-1"
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "image.tar"
            inspected, config_digest, manifest_digest = self._write_image_archive(path, image=image, classic_layout=True)
            archive_identity = MODULE._archive_image_identity(path, image, inspected)
        inspected.update(docker_inspect_id=config_digest, build_manifest_digest=manifest_digest)
        self.assertEqual(MODULE._docker_store_identity_mode(inspected, archive_identity), "config-digest")

    def test_archive_identity_rejects_wrong_tag_platform_config_rootfs_and_layer(self) -> None:
        import tempfile

        image = "hardwarestatus-nginx-qualified:123-1"
        cases = (
            {"tags": ["untrusted/image:latest"]},
            {"os_name": "windows"},
            {"architecture": "arm64"},
            {"inspect_config": {"Env": ["PATH=/untrusted"]}},
            {"inspect_diff_ids": ["sha256:" + "0" * 64]},
            {"corrupt_layer": True},
        )
        for options in cases:
            with self.subTest(options=options), tempfile.TemporaryDirectory() as temporary:
                path = Path(temporary) / "image.tar"
                inspected, _, _ = self._write_image_archive(path, image=image, **options)
                with self.assertRaises(MODULE.QualificationFailure):
                    MODULE._archive_image_identity(path, image, inspected)

    def test_unknown_docker_inspect_identity_fails_closed(self) -> None:
        identity = {
            "docker_inspect_id": "sha256:" + "0" * 64,
            "build_manifest_digest": "sha256:" + "1" * 64,
        }
        archive = {"docker_save_config_digest": "sha256:" + "2" * 64}
        with self.assertRaises(MODULE.QualificationFailure):
            MODULE._docker_store_identity_mode(identity, archive)

    def test_failed_archive_identity_does_not_publish_partial_delivery_artifact(self) -> None:
        import shutil
        import tempfile
        import subprocess

        image = "hardwarestatus-nginx-qualified:123-1"
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fixture = root / "fixture.tar"
            inspected, _, manifest_digest = self._write_image_archive(fixture, image=image)
            identity = {
                **inspected,
                "image": image,
                "docker_inspect_id": "sha256:" + "0" * 64,
                "build_manifest_digest": manifest_digest,
            }

            def save_fixture(name: str, argv: list[str], report_dir: Path, timeout: int = 900):
                self.assertEqual(name, "docker-image-save")
                destination = Path(argv[argv.index("--output") + 1])
                shutil.copyfile(fixture, destination)
                return subprocess.CompletedProcess(argv, 0, "", "")

            report_dir = root / "report"
            report_dir.mkdir()
            with mock.patch.object(MODULE, "_command", side_effect=save_fixture):
                with self.assertRaises(MODULE.QualificationFailure):
                    MODULE._save_qualified_image(image, identity, report_dir)
            self.assertFalse((report_dir / "deployable").exists())

    def test_dockerfile_pins_base_and_stable_repository_constraints(self) -> None:
        dockerfile = (ROOT / "packaging" / "nginx-derived" / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("FROM docker.io/library/nginx@" + MODULE.BASE_INDEX_DIGEST, dockerfile)
        self.assertIn('segment[5] != "v3.24"', dockerfile)
        self.assertIn('segment[6] != "main"', dockerfile)
        self.assertIn('segment[6] != "community"', dockerfile)
        self.assertNotIn("edge", dockerfile)
        for package, version in MODULE.PACKAGE_FLOORS.items():
            self.assertIn("'" + package + ">=" + version + "'", dockerfile)

    def test_workflow_has_read_only_permissions_and_no_registry_publish(self) -> None:
        workflow = (ROOT / ".github" / "workflows" / "build-qualified-nginx.yml").read_text(encoding="utf-8")
        self.assertIn("permissions:\n  contents: read", workflow)
        self.assertNotIn("packages: write", workflow)
        self.assertNotIn("docker push", workflow)
        self.assertIn("if: always()", workflow)
        self.assertIn("actions/upload-artifact@b7c566a772e6b6bfb58ed0dc250532a479d7789f", workflow)


if __name__ == "__main__":
    unittest.main()
