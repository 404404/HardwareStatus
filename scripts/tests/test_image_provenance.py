import copy
import gzip
import hashlib
import importlib.util
import inspect
import io
import json
import pathlib
import re
import sys
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import ANY, Mock, patch


SCRIPT = pathlib.Path(__file__).parents[1] / "validate_image_provenance.py"
sys.path.insert(0, str(SCRIPT.parent))
sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / "tests"))
from client_compatibility_contract import CLIENT_3_0_1
from test_candidate_publish_state import parse_workflow
SPEC = importlib.util.spec_from_file_location("validate_image_provenance", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)

SMOKE_SCRIPT = pathlib.Path(__file__).parents[1] / "client_image_smoke.py"
SMOKE_SPEC = importlib.util.spec_from_file_location("client_image_smoke", SMOKE_SCRIPT)
SMOKE = importlib.util.module_from_spec(SMOKE_SPEC)
SMOKE_SPEC.loader.exec_module(SMOKE)

QUALIFICATION_SCRIPT = pathlib.Path(__file__).parents[1] / "validate_candidate_images.py"
QUALIFICATION_SPEC = importlib.util.spec_from_file_location(
    "validate_candidate_images_for_preview_tests", QUALIFICATION_SCRIPT
)
QUALIFICATION = importlib.util.module_from_spec(QUALIFICATION_SPEC)
sys.modules[QUALIFICATION_SPEC.name] = QUALIFICATION
QUALIFICATION_SPEC.loader.exec_module(QUALIFICATION)

PREVIEW_EXPORT_SCRIPT = pathlib.Path(__file__).parents[1] / "export_preview_images.py"
PREVIEW_EXPORT_SPEC = importlib.util.spec_from_file_location(
    "export_preview_images", PREVIEW_EXPORT_SCRIPT
)
PREVIEW_EXPORT = importlib.util.module_from_spec(PREVIEW_EXPORT_SPEC)
sys.modules[PREVIEW_EXPORT_SPEC.name] = PREVIEW_EXPORT
PREVIEW_EXPORT_SPEC.loader.exec_module(PREVIEW_EXPORT)


REVISION = "a" * 40
CREATED = "2026-07-21T00:00:00Z"
SOURCE = "https://github.com/404404/HardwareStatus"
PRODUCT_VERSION = "3.0"
CANDIDATE_TAG = "3.0-" + REVISION
PREVIEW_LAYER_BYTES = b"synthetic Docker layer tar payload"
PREVIEW_LAYER_DIFF_ID = "sha256:" + hashlib.sha256(PREVIEW_LAYER_BYTES).hexdigest()
PREVIEW_LAYER_ARCHIVE_BYTES = gzip.compress(PREVIEW_LAYER_BYTES, mtime=0)


def valid_inspect():
    return {
        "Id": "sha256:" + "b" * 64,
        "Config": {
            "Entrypoint": ["/usr/local/bin/hardwarestatus-server"],
            "Labels": {
                "org.opencontainers.image.title": "HardwareStatus Server",
                "org.opencontainers.image.description": "read-only dashboard",
                "org.opencontainers.image.version": PRODUCT_VERSION,
                "org.opencontainers.image.revision": REVISION,
                "org.opencontainers.image.created": CREATED,
                "org.opencontainers.image.source": SOURCE,
                "org.opencontainers.image.licenses": "MIT",
                "io.hardwarestatus.component": "server",
                **MODULE.SERVER_RUNTIME_LABELS,
            },
            "Env": [
                "HARDWARESTATUS_CLIENT_VERSION=" + PRODUCT_VERSION,
                "HARDWARESTATUS_CLIENT_REVISION=" + REVISION,
                "HARDWARESTATUS_CLIENT_BUILD_TIME=" + CREATED,
            ],
        },
    }


def validate(payload):
    return MODULE.validate_inspect(
        payload,
        expected_title="HardwareStatus Server",
        expected_entrypoint=["/usr/local/bin/hardwarestatus-server"],
        version=PRODUCT_VERSION,
        revision=payload["Config"]["Labels"]["org.opencontainers.image.revision"],
        created=payload["Config"]["Labels"]["org.opencontainers.image.created"],
        source=SOURCE,
    )


class ImageProvenanceTests(unittest.TestCase):
    @staticmethod
    def _preview_labels(component, version=PRODUCT_VERSION):
        return {
            "org.opencontainers.image.title": f"HardwareStatus {component.title()}",
            "org.opencontainers.image.version": version,
            "org.opencontainers.image.revision": REVISION,
            "org.opencontainers.image.source": SOURCE,
            "io.hardwarestatus.component": component,
            "io.hardwarestatus.unifi.catalog.revision": "b" * 40,
            "io.hardwarestatus.unifi.catalog.schema_version": "2",
            "io.hardwarestatus.unifi.catalog.sha256": "c" * 64,
        }

    @classmethod
    def _preview_config_bytes(cls, component, version=PRODUCT_VERSION):
        return json.dumps(
            {
                "architecture": "amd64",
                "os": "linux",
                "created": "2026-07-21T00:00:00Z",
                "config": {
                    "Env": ["MODE=" + component],
                    "Entrypoint": ["/entrypoint"],
                    "WorkingDir": "/app",
                    "Labels": cls._preview_labels(component, version),
                },
                "rootfs": {"type": "layers", "diff_ids": [PREVIEW_LAYER_DIFF_ID]},
                "history": [],
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")

    def _preview_inspect(self, component, reference, version=PRODUCT_VERSION):
        return [{
            # The active image-store Id may differ from a Docker-save config
            # reserialization; the archive is linked by config semantics and RootFS.
            "Id": "sha256:" + ("d" if component == "server" else "e") * 64,
            "Os": "linux",
            "Architecture": "amd64",
            "Created": "2026-07-21T00:00:00Z",
            "RepoTags": [reference],
            "RootFS": {"Type": "layers", "Layers": [PREVIEW_LAYER_DIFF_ID]},
            "Config": {
                "Env": ["MODE=" + component],
                "Entrypoint": ["/entrypoint"],
                "WorkingDir": "/app",
                "Labels": self._preview_labels(component, version),
            },
        }]

    def test_preview_export_requires_exact_platform_provenance_and_catalog(self):
        reference = "hardwarestatus-server:3.0-" + REVISION
        payload = self._preview_inspect("server", reference)
        verified = PREVIEW_EXPORT.validate_inspect(
            payload,
            component="server",
            reference=reference,
            source_sha=REVISION,
            catalog_revision="b" * 40,
            catalog_schema_version=2,
            catalog_sha256="c" * 64,
        )
        self.assertEqual(verified["docker_inspect_id"], "sha256:" + "d" * 64)
        self.assertEqual(verified["platform"], "linux/amd64")

        mutations = (
            (lambda item: item.update(Architecture="arm64"), "platform"),
            (lambda item: item.update(Id="not-a-digest"), "config"),
            (lambda item: item["Config"]["Labels"].update({
                "org.opencontainers.image.revision": "f" * 40
            }), "revision"),
            (lambda item: item["Config"]["Labels"].update({
                "io.hardwarestatus.unifi.catalog.sha256": "0" * 64
            }), "Catalog"),
            (lambda item: item.update(RepoTags=["hardwarestatus-server:latest"]), "tag"),
        )
        for mutate, label in mutations:
            with self.subTest(invalid=label):
                changed = copy.deepcopy(payload)
                mutate(changed[0])
                with self.assertRaises(PREVIEW_EXPORT.ExportError):
                    PREVIEW_EXPORT.validate_inspect(
                        changed,
                        component="server",
                        reference=reference,
                        source_sha=REVISION,
                        catalog_revision="b" * 40,
                        catalog_schema_version=2,
                        catalog_sha256="c" * 64,
                    )

    def test_3_2_preview_identity_is_strictly_local_and_full_sha(self):
        tag = "3.2-preview-" + REVISION
        MODULE.validate_local_preview_identity(tag, "3.2-preview", REVISION)
        MODULE.validate_local_preview_references(
            server_image="hardwarestatus-server:" + tag,
            client_image="hardwarestatus-client:" + tag,
            components="server-client",
            candidate_tag=tag,
            product_version="3.2-preview",
            revision=REVISION,
        )
        with self.assertRaises(MODULE.ValidationError):
            MODULE.validate_candidate_tag(tag, "3.2-preview", REVISION)
        with self.assertRaises(MODULE.ValidationError):
            MODULE.validate_local_preview_identity("3.2-preview-" + REVISION[:12], "3.2-preview", REVISION)
        for invalid in (
            {"server_image": "ghcr.io/404404/hardwarestatus-server:" + tag,
             "client_image": "hardwarestatus-client:" + tag, "components": "server-client"},
            {"server_image": "hardwarestatus-server:" + tag,
             "client_image": None, "components": "server"},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(MODULE.ValidationError):
                MODULE.validate_local_preview_references(
                    **invalid, candidate_tag=tag, product_version="3.2-preview", revision=REVISION
                )

    def test_3_2_preview_qualification_is_not_a_formal_release_line(self):
        with self.assertRaises(QUALIFICATION.QualificationError):
            QUALIFICATION.validate_component_scope("3.2-preview", "server-client")
        sha = REVISION
        tag = "3.2-preview-" + sha
        args = SimpleNamespace(
            version="3.2-preview", components="server-client", reference_mode="local",
            revision=sha, candidate_tag=tag,
            server_image="hardwarestatus-server:" + tag,
            client_image="hardwarestatus-client:" + tag,
            rc3_client_image=QUALIFICATION.RC3_CLIENT_IMAGE,
        )
        self.assertEqual(QUALIFICATION.validate_local_preview_contract(args), ("server", "client"))
        for field, value in (
            ("reference_mode", "registry-digest"),
            ("components", "server"),
            ("candidate_tag", "3.2-preview-" + sha[:12]),
            ("server_image", "hardwarestatus-server:latest"),
            ("rc3_client_image", "ghcr.io/example/client:fake"),
        ):
            mutated = copy.copy(args)
            setattr(mutated, field, value)
            with self.subTest(field=field), self.assertRaises(QUALIFICATION.QualificationError):
                QUALIFICATION.validate_local_preview_contract(mutated)

    def test_preview_export_saves_only_verified_candidate_refs_and_hashes_archive(self):
        class FakeDockerSave:
            def __init__(self, command, **kwargs):
                self.command = command
                archive_bytes = io.BytesIO()
                with tarfile.open(fileobj=archive_bytes, mode="w") as archive:
                    entries = []
                    for reference in command[3:]:
                        component = "server" if reference.startswith("hardwarestatus-server:") else "client"
                        version = "3.2-preview" if ":3.2-preview-" in reference else "3.0"
                        config_name = component + ".json"
                        config_bytes = self_test._preview_config_bytes(component, version)
                        layer_name = component + "/layer.tar"
                        entries.append({
                            "Config": config_name,
                            "RepoTags": [reference],
                            "Layers": [layer_name],
                        })
                        member = tarfile.TarInfo(config_name)
                        member.size = len(config_bytes)
                        archive.addfile(member, io.BytesIO(config_bytes))
                        member = tarfile.TarInfo(layer_name)
                        member.size = len(PREVIEW_LAYER_ARCHIVE_BYTES)
                        archive.addfile(member, io.BytesIO(PREVIEW_LAYER_ARCHIVE_BYTES))
                    manifest_bytes = json.dumps(entries, separators=(",", ":")).encode("utf-8")
                    manifest_member = tarfile.TarInfo("manifest.json")
                    manifest_member.size = len(manifest_bytes)
                    archive.addfile(manifest_member, io.BytesIO(manifest_bytes))
                self.stdout = io.BytesIO(archive_bytes.getvalue())

            def wait(self):
                return 0

        def fake_inspect(command, **kwargs):
            reference = command[-1]
            component = "server" if reference.startswith("hardwarestatus-server:") else "client"
            version = "3.2-preview" if ":3.2-preview-" in reference else "3.0"
            return SimpleNamespace(
                stdout=json.dumps(self._preview_inspect(component, reference, version))
            )

        self_test = self
        docker_save = Mock(side_effect=FakeDockerSave)
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(PREVIEW_EXPORT.subprocess, "run", side_effect=fake_inspect), \
                patch.object(PREVIEW_EXPORT.subprocess, "Popen", docker_save):
            archive, manifest_path = PREVIEW_EXPORT.export_images(
                source_sha=REVISION,
                catalog_revision="b" * 40,
                catalog_schema_version=2,
                catalog_sha256="c" * 64,
                output_dir=pathlib.Path(directory),
            )
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            with gzip.open(archive, "rb") as stream, tarfile.open(fileobj=stream, mode="r:") as saved:
                self.assertEqual(set(saved.getnames()), {
                    "server.json",
                    "server/layer.tar",
                    "client.json",
                    "client/layer.tar",
                    "manifest.json",
                })
            self.assertEqual(manifest["archive"]["sha256"], PREVIEW_EXPORT.sha256_file(archive))
            self.assertEqual(manifest["images"]["server"]["docker_inspect_id"], "sha256:" + "d" * 64)
            self.assertEqual(manifest["images"]["client"]["docker_inspect_id"], "sha256:" + "e" * 64)
            self.assertEqual(
                manifest["images"]["server"]["docker_save_config_digest"],
                "sha256:" + hashlib.sha256(self._preview_config_bytes("server")).hexdigest(),
            )
            docker_save.assert_called_once_with([
                "docker", "image", "save",
                "hardwarestatus-server:3.0-" + REVISION,
                "hardwarestatus-client:3.0-" + REVISION,
            ], stdout=ANY, stderr=ANY)

            preview32_archive, preview32_manifest_path = PREVIEW_EXPORT.export_images(
                source_sha=REVISION,
                catalog_revision="b" * 40,
                catalog_schema_version=2,
                catalog_sha256="c" * 64,
                output_dir=pathlib.Path(directory) / "preview32",
                product_version="3.2-preview",
            )
            preview32_manifest = json.loads(preview32_manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(preview32_manifest["product_version"], "3.2-preview")
            self.assertEqual(preview32_manifest["candidate_tag"], "3.2-preview-" + REVISION)
            self.assertEqual(
                preview32_archive.name,
                "hardwarestatus-3.2-preview-images-" + REVISION + ".tar.gz",
            )
            self.assertEqual(preview32_manifest["images"]["server"]["version"], "3.2-preview")
            self.assertEqual(
                [command[3:] for command in docker_save.call_args_list[-1].args],
                [[
                    "hardwarestatus-server:3.2-preview-" + REVISION,
                    "hardwarestatus-client:3.2-preview-" + REVISION,
                ]],
            )
            with self.assertRaises(PREVIEW_EXPORT.ExportError):
                PREVIEW_EXPORT.export_images(
                    source_sha=REVISION,
                    catalog_revision="b" * 40,
                    catalog_schema_version=2,
                    catalog_sha256="c" * 64,
                    output_dir=pathlib.Path(directory) / "unsupported",
                    product_version="3.1",
                )

            wrong_archive_path = pathlib.Path(directory) / "wrong-config.tar.gz"
            server_reference = "hardwarestatus-server:3.0-" + REVISION
            expected_images = {
                "server": PREVIEW_EXPORT.validate_inspect(
                    self._preview_inspect("server", server_reference),
                    component="server",
                    reference=server_reference,
                    source_sha=REVISION,
                    catalog_revision="b" * 40,
                    catalog_schema_version=2,
                    catalog_sha256="c" * 64,
                )
            }
            wrong_config = self._preview_config_bytes("client")
            with wrong_archive_path.open("wb") as raw, gzip.GzipFile(
                filename="", mode="wb", fileobj=raw, mtime=0
            ) as compressed, tarfile.open(fileobj=compressed, mode="w|") as saved:
                wrong_manifest = json.dumps([{
                    "Config": "server.json",
                    "RepoTags": [server_reference],
                    "Layers": ["server/layer.tar"],
                }]).encode("utf-8")
                member = tarfile.TarInfo("manifest.json")
                member.size = len(wrong_manifest)
                saved.addfile(member, io.BytesIO(wrong_manifest))
                member = tarfile.TarInfo("server.json")
                member.size = len(wrong_config)
                saved.addfile(member, io.BytesIO(wrong_config))
                member = tarfile.TarInfo("server/layer.tar")
                member.size = len(PREVIEW_LAYER_ARCHIVE_BYTES)
                saved.addfile(member, io.BytesIO(PREVIEW_LAYER_ARCHIVE_BYTES))
            with self.assertRaises(PREVIEW_EXPORT.ExportError):
                PREVIEW_EXPORT.verify_saved_archive(wrong_archive_path, expected_images)

    def test_preview_export_workflow_is_after_qualification_and_uses_read_only_artifact(self):
        root = pathlib.Path(__file__).resolve().parents[2]
        workflow = parse_workflow(root / ".github/workflows/ci.yml")
        image_job = workflow["jobs"]["images"]
        steps = image_job["steps"]
        names = {step.get("name"): index for index, step in enumerate(steps) if step.get("name")}
        export = names["Export exact qualified local images for isolated Preview"]
        smoke = names["Run authenticated 3.0.1 Physical Client compatibility smoke against 3.2 Preview"]
        qualify = names["Run shared local image qualification without registry writes"]
        self.assertGreater(export, smoke)
        self.assertGreater(export, qualify)
        self.assertIn("scripts/export_preview_images.py", steps[export]["run"])
        self.assertIn('"$SOURCE_SHA"', steps[export]["run"])
        self.assertIn("--product-version 3.2-preview", steps[export]["run"])
        upload = steps[export + 1]
        self.assertEqual(
            upload["uses"],
            "actions/upload-artifact@b7c566a772e6b6bfb58ed0dc250532a479d7789f",
        )
        self.assertEqual(upload["with"]["if-no-files-found"], "error")
        self.assertEqual(upload["if"], "success()")
        self.assertEqual(image_job.get("permissions"), None)
        self.assertEqual(workflow.get("permissions", {}).get("contents"), "read")
        self.assertNotIn("packages", workflow.get("permissions", {}))

    def test_pr_images_job_runs_authenticated_fixed_3_0_1_client_interop_smoke(self):
        root = pathlib.Path(__file__).parents[2]
        workflow = parse_workflow(root / ".github/workflows/ci.yml")
        steps = workflow["jobs"]["images"]["steps"]
        names = {step.get("name"): step for step in steps}
        smoke = names["Run authenticated 3.0.1 Physical Client compatibility smoke against 3.2 Preview"]

        self.assertEqual(
            smoke["env"]["CLIENT_3_0_1_IMAGE"], CLIENT_3_0_1["image"]
        )
        self.assertIn("--client-baseline-3-0-1", smoke["run"])
        self.assertIn("--client-version 3.0.1", smoke["run"])
        self.assertIn('hardwarestatus-server:3.2-preview-${SOURCE_SHA}', smoke["run"])
        self.assertIn("--version 3.2-preview", smoke["run"])
        self.assertIn(
            "--client-source-sha " + CLIENT_3_0_1["revision"], smoke["run"]
        )
        self.assertIn("--rc3-client-image \"$RC3_CLIENT_IMAGE\"", smoke["run"])
        self.assertIn("--catalog-revision \"$CATALOG_REVISION\"", smoke["run"])
        self.assertIn("--runtime-report", smoke["run"])
        self.assertLess(
            steps.index(names["Run shared local image qualification without registry writes"]),
            steps.index(smoke),
        )

    def test_3_0_runtime_provenance_is_explicit_and_fail_closed(self):
        config = {"Labels": dict(MODULE.SERVER_RUNTIME_LABELS)}
        MODULE.validate_runtime_labels(config, component="server", version="3.0")
        config["Labels"].pop("io.hardwarestatus.build.go.version")
        with self.assertRaises(MODULE.ValidationError):
            MODULE.validate_runtime_labels(config, component="server", version="3.0")
        # Historical image contracts retain their original runtime metadata.
        MODULE.validate_runtime_labels({"Labels": {}}, component="server", version="2.8")

    def test_3_0_1_and_3_1_keep_the_same_pinned_server_runtime_contract(self):
        for version in ("3.0.1", "3.1"):
            with self.subTest(version=version):
                MODULE.validate_runtime_labels(
                    {"Labels": dict(MODULE.SERVER_RUNTIME_LABELS)},
                    component="server", version=version,
                )
        self.assertTrue(MODULE.PRODUCT_VERSION_PATTERN.fullmatch("3.0.1"))
        self.assertTrue(MODULE.PRODUCT_VERSION_PATTERN.fullmatch("3.1"))
        self.assertFalse(MODULE.PRODUCT_VERSION_PATTERN.fullmatch("3.1.2.3"))

    def test_preview_go_patch_pin_and_legacy_release_provenance(self):
        preview = {"Labels": dict(MODULE.SERVER_PREVIEW_RUNTIME_LABELS)}
        MODULE.validate_runtime_labels(preview, component="server", version=MODULE.PREVIEW_VERSION)
        MODULE.validate_runtime_labels(preview, component="server", version="3.2")
        mixed = {"Labels": dict(MODULE.SERVER_PREVIEW_RUNTIME_LABELS)}
        mixed["Labels"]["io.hardwarestatus.build.go.base"] = MODULE.SERVER_RUNTIME_LABELS["io.hardwarestatus.build.go.base"]
        with self.assertRaises(MODULE.ValidationError):
            MODULE.validate_runtime_labels(mixed, component="server", version="3.2")
        with self.assertRaises(MODULE.ValidationError):
            MODULE.validate_runtime_labels(
                {"Labels": dict(MODULE.SERVER_RUNTIME_LABELS)},
                component="server", version=MODULE.PREVIEW_VERSION,
            )

    def test_3_0_client_runtime_provenance_requires_pinned_python_and_alpine(self):
        MODULE.validate_runtime_labels(
            {"Labels": dict(MODULE.CLIENT_RUNTIME_LABELS)},
            component="client",
            version="3.0",
        )
        wrong = dict(MODULE.CLIENT_RUNTIME_LABELS)
        wrong["io.hardwarestatus.runtime.python"] = "3.8"
        with self.assertRaises(MODULE.ValidationError):
            MODULE.validate_runtime_labels({"Labels": wrong}, component="client", version="3.0")

    def test_actual_client_runtime_inventory_requires_supported_versions_and_stable_repositories(self):
        packages = {
            "ca-certificates": "ca-certificates-2026-r0",
            "python3": "python3-3.14.10-r2",
            "py3-psutil": "py3-psutil-7.2.2-r0",
            "py3-yaml": "py3-yaml-6.0.3-r2",
            "iproute2": "iproute2-1-r0",
            "procps": "procps-1-r0",
            "smartmontools": "smartmontools-7.5-r0",
            "util-linux": "util-linux-2.42.3-r1",
            "openssh-client-default": "openssh-client-default-10-r0",
        }
        report = {
            "alpine_release": "3.24.4", "python": "3.14.10", "architecture": "x86_64",
            "psutil": "7.2.2", "pyyaml": "6.0.3", "smartctl": "smartctl 7.5",
            "openssh": "OpenSSH_10.3", "openssl": "OpenSSL 3",
            "tls_default_ca_exists": True, "packages": packages,
            "apk_repositories": [
                "https://dl-cdn.alpinelinux.org/alpine/v3.24/main",
                "https://dl-cdn.alpinelinux.org/alpine/v3.24/community",
            ],
        }
        result = SimpleNamespace(stdout=json.dumps(report))
        with patch.object(SMOKE, "_run", return_value=result):
            self.assertEqual(SMOKE._inspect_client_runtime("candidate")["python"], "3.14.10")
        report["alpine_release"] = "3.13.12"
        with patch.object(SMOKE, "_run", return_value=SimpleNamespace(stdout=json.dumps(report))):
            with self.assertRaises(SMOKE.SmokeFailure):
                SMOKE._inspect_client_runtime("wrong-runtime")
        report["alpine_release"] = "3.24.4"
        report["apk_repositories"].append(
            "https://dl-cdn.alpinelinux.org/alpine/edge/testing"
        )
        with patch.object(SMOKE, "_run", return_value=SimpleNamespace(stdout=json.dumps(report))):
            with self.assertRaisesRegex(
                SMOKE.SmokeFailure, "non-stable APK repository"
            ):
                SMOKE._inspect_client_runtime("testing-repository")

    def test_apk_runtime_inventory_does_not_count_subpackages_as_base_packages(self):
        manifest = [
            "iproute2-7.0.0-r0",
            "iproute2-minimal-7.0.0-r0",
            "iproute2-ss-7.0.0-r0",
            "iproute2-tc-7.0.0-r0",
            "python3-3.14.10-r2",
            "python3-ndbm-3.14.10-r3",
            "python3-pyc-3.14.10-r2",
            "procps-ng-4.0.6-r0",
        ]
        for apk_name, expected in (
            ("iproute2", ["iproute2-7.0.0-r0"]),
            ("python3", ["python3-3.14.10-r2"]),
            ("procps-ng", ["procps-ng-4.0.6-r0"]),
        ):
            exact = [
                line for line in manifest
                if re.match(r"^" + re.escape(apk_name) + r"-[0-9]", line)
            ]
            self.assertEqual(exact, expected)

    def test_runtime_inventory_reports_only_allowlisted_probe_failure_identifier(self):
        result = SimpleNamespace(
            stdout=json.dumps({"probe_error": "apk-policy:procps-ng"})
        )
        with patch.object(SMOKE, "_run", return_value=result):
            with self.assertRaisesRegex(
                SMOKE.SmokeFailure, "apk-policy:procps-ng"
            ):
                SMOKE._inspect_client_runtime("candidate")

    def test_client_runtime_probe_imports_regex_inside_the_container(self):
        source = inspect.getsource(SMOKE._inspect_client_runtime)
        self.assertRegex(
            source,
            r"code = r'''import [^\n]*\bre\b",
        )

    def test_smoke_failure_names_safe_operation_without_echoing_command_or_stderr(self):
        secret = "smoke-secret-must-not-appear"
        stderr = "private docker diagnostic must not appear"
        result = SimpleNamespace(returncode=1, stdout="", stderr=stderr)
        with patch.object(SMOKE.subprocess, "run", return_value=result):
            with self.assertRaises(SMOKE.SmokeFailure) as caught:
                SMOKE._run(
                    ["docker", "run", "--env", "DEVICE_TOKEN=" + secret],
                    operation="RC3 compatibility Client startup",
                )
        message = str(caught.exception)
        self.assertIn("RC3 compatibility Client startup", message)
        self.assertIn("exit code 1", message)
        self.assertNotIn("docker", message)
        self.assertNotIn(secret, message)
        self.assertNotIn(stderr, message)

    def test_smoke_timeout_does_not_echo_command_or_output(self):
        secret = "timeout-secret-must-not-appear"
        with patch.object(
            SMOKE.subprocess,
            "run",
            side_effect=SMOKE.subprocess.TimeoutExpired(
                cmd=["docker", "run", secret], timeout=30, output=secret, stderr=secret
            ),
        ):
            with self.assertRaises(SMOKE.SmokeFailure) as caught:
                SMOKE._run(
                    ["docker", "run", secret],
                    timeout=30,
                    operation="Client image runtime inventory",
                )
        message = str(caught.exception)
        self.assertEqual(message, "Client image runtime inventory timed out")
        self.assertNotIn(secret, message)

    def test_frontend_smoke_failures_have_safe_scenario_specific_operation_names(self):
        operations = []

        def record_run(*args, **kwargs):
            operations.append(kwargs.get("operation"))
            return SimpleNamespace(returncode=0, stdout="FRONTEND_RENDER=PASS")

        with patch.object(SMOKE, "_run", side_effect=record_run):
            SMOKE._verify_unifi_frontend_render({}, pathlib.Path("."), "udm-se")
            SMOKE._verify_unifi_frontend_render({}, pathlib.Path("."), "ucg-max")

        self.assertEqual(
            operations,
            [
                "render isolated UDM SE/RPS frontend fixture",
                "render isolated RPS/Pro Max frontend fixture",
            ],
        )

    def test_server_image_smoke_checks_udw_only_in_site_fixture_that_contains_it(self):
        def port_records(device_id, model_id, count):
            return [
                {"device_id": device_id, "model_id": model_id, "port_idx": index}
                for index in range(1, count + 1)
            ]

        ucg_ports = (
            port_records("fixture-promax24", "USW-Pro-Max-24-PoE", 26)
            + port_records("fixture-udw", "UDW", 20)
        )
        ucg_projection = {
            "profile": "ucg-max", "stale": False,
            "transport": {"status": "available"},
            "api": {"status": "available", "telemetry": {
                "ports": ucg_ports, "port_summary": {"poe_total_power_w": 3.25},
            }},
            "rps": {"devices": [{
                "device_id": "fixture-rps", "total_output_power_w": 101,
                "ports": [{}] * 6,
            }]},
        }
        SMOKE._verify_unifi_fixture_projection(ucg_projection, "ucg-max")

        udm_ports = (
            port_records("fixture-udm", "UDM-SE", 11)
            + port_records("fixture-prohd", "USW-Pro-HD-24", 28)
            + port_records("fixture-promax", "USW-Pro-Max-24-PoE", 26)
        )
        udm_projection = {
            # This supplied source snapshot is older than UniFi's freshness
            # threshold; report acceptance must not make archived telemetry fresh.
            "profile": "auto", "stale": True,
            "transport": {"status": "available"},
            "api": {"status": "partial", "endpoints": [{
                "name": "target_identity", "required": True, "status": "error",
                "error": {"code": "api_target_identity_unresolved"},
            }], "telemetry": {"identity": None, "ports": udm_ports}},
            "rps": {"stale": True, "devices": [{
                "device_id": "fixture-rps", "total_output_power_w": 126,
                "ports": [
                    {"index": 3, "measured_power_w": 24,
                     "protected_device_model": "UniFi Dream Machine PRO SE"},
                    {"index": 5, "measured_power_w": 23,
                     "protected_device_model": "USW Pro HD 24"},
                    {"index": 6, "measured_power_w": 79,
                     "protected_device_model": "USW Pro Max 24 PoE"},
                    {}, {}, {},
                ],
            }]},
            "system": {"cpu_temperature_c": 48.2, "cpu_usage_percent": None},
            "fans": [{"supported": "unknown"}] * 4,
            "storage": {"hdd": {"present": "unknown"}},
        }
        SMOKE._verify_unifi_fixture_projection(udm_projection, "udm-se")

    def test_server_image_smoke_completeness_error_is_bounded_and_secret_free(self):
        secret = "do-not-print-fixture-secret"
        projection = {
            "stale": True,
            "transport": {"status": "unavailable"},
            "api": {"status": "unavailable", "error": {"message": secret}},
            "rps": {"devices": [{"ports": [{}]}]},
        }
        with self.assertRaises(SMOKE.SmokeFailure) as caught:
            SMOKE._verify_unifi_fixture_projection(projection, "udm-se")
        message = str(caught.exception)
        self.assertIn("transport=unavailable", message)
        self.assertIn("rps_port_counts=[1]", message)
        self.assertNotIn(secret, message)

    def test_rc3_smoke_contract_diagnostic_reports_only_safe_match_flags(self):
        secret = "private-build-value"
        mismatch = SMOKE._rc3_report_contract_mismatch({
            "protocol_mode": "legacy",
            "stale": True,
            "client_build": {"version": secret, "revision": secret},
            "unifi": {"profile": secret},
        })
        self.assertIn("mode=no", mismatch)
        self.assertIn("version=no", mismatch)
        self.assertIn("profile_value=other", mismatch)
        self.assertNotIn(secret, mismatch)

    def test_rc3_smoke_waits_for_new_received_at_not_cached_device_projection(self):
        previous = "2026-11-29T16:01:00Z"
        self.assertFalse(SMOKE._is_new_report({"received_at": previous}, previous))
        self.assertFalse(SMOKE._is_new_report({"received_at": None}, previous))
        self.assertTrue(SMOKE._is_new_report({"received_at": "2026-11-29T16:01:03Z"}, previous))

    def test_publisher_preserves_component_metadata(self):
        workflow = (
            pathlib.Path(__file__).resolve().parents[2]
            / ".github/workflows/publish-2.5-candidate-images.yml"
        ).read_text(encoding="utf-8")
        self.assertIn("name: Publish 2.5 Candidate Images", workflow)
        self.assertIn('PRODUCT_VERSION: "2.5"', workflow)
        self.assertIn('echo "candidate_tag=${PRODUCT_VERSION}-${GITHUB_SHA::12}"', workflow)
        self.assertIn('echo "product_version=${PRODUCT_VERSION}"', workflow)
        self.assertNotIn("2.3-preview", workflow)
        self.assertIn("org.opencontainers.image.title=HardwareStatus Server", workflow)
        self.assertIn("org.opencontainers.image.title=HardwareStatus Client", workflow)
        self.assertIn("io.hermesstatus.component=server", workflow)
        self.assertIn("io.hermesstatus.component=client", workflow)
        for label in (
            "org.opencontainers.image.version=${{ steps.provenance.outputs.product_version }}",
            "org.opencontainers.image.revision=${{ github.sha }}",
            "org.opencontainers.image.created=${{ steps.provenance.outputs.build_date }}",
            "org.opencontainers.image.source=${{ env.IMAGE_SOURCE }}",
            "org.opencontainers.image.licenses=MIT",
        ):
            self.assertEqual(workflow.count(label), 2)

    def test_ci_workflow_separates_candidate_tag_from_product_version(self):
        workflow = (
            pathlib.Path(__file__).resolve().parents[2] / ".github/workflows/ci.yml"
        ).read_text(encoding="utf-8")
        self.assertNotIn("scripts/candidate_tag_contract.py --version 3.0 --revision", workflow)
        self.assertNotIn("GITHUB_SHA::12", workflow)
        self.assertIn("ref: ${{ github.event.pull_request.head.sha || github.sha }}", workflow)
        self.assertIn('test "$SOURCE_SHA" = "$(git rev-parse HEAD)"', workflow)
        self.assertIn('candidate_tag="3.2-preview-${SOURCE_SHA}"', workflow)
        self.assertIn('echo "product_version=3.2-preview"', workflow)
        self.assertIn("VERSION=${{ steps.provenance.outputs.product_version }}", workflow)
        self.assertIn("hardwarestatus-server:${{ steps.provenance.outputs.candidate_tag }}", workflow)
        self.assertIn("hardwarestatus-client:${{ steps.provenance.outputs.candidate_tag }}", workflow)
        self.assertIn("CATALOG_SCHEMA_VERSION=${{ needs.catalog.outputs.schema_version }}", workflow)
        self.assertIn("python3 scripts/validate_candidate_images.py", workflow)
        self.assertIn("--reference-mode local", workflow)
        self.assertIn("--local-preview", workflow)
        self.assertIn("hardwarestatus-3.2-preview-images-${{ steps.provenance.outputs.vcs_ref }}", workflow)

    def test_3_0_candidate_tag_uses_exact_full_source_sha(self):
        from candidate_publish_state import candidate_tag

        complete = candidate_tag(REVISION, "3.0")
        self.assertEqual(complete, "3.0-" + REVISION)
        MODULE.validate_candidate_tag(complete, "3.0", REVISION)
        same_prefix_other_sha = "a" * 12 + "b" * 28
        for bad_tag in (
            "3.0-" + REVISION[:12],
            "3.0-" + same_prefix_other_sha,
            "3.0-" + "a" * 13,
            "3.0-" + "a" * 39,
            "3.0-" + "a" * 41,
            "3.0-" + "A" * 40,
            "3.1-" + REVISION,
            "2.8-" + REVISION,
        ):
            with self.subTest(candidate_tag=bad_tag), self.assertRaises(MODULE.ValidationError):
                MODULE.validate_candidate_tag(bad_tag, "3.0", REVISION)
        with self.assertRaises(MODULE.ValidationError):
            MODULE.validate_candidate_tag(complete, "3.0", "b" * 40)

    def test_historical_2x_candidate_tag_shapes_remain_supported(self):
        for version in ("2.5", "2.7", "2.8"):
            MODULE.validate_candidate_tag(version + "-" + REVISION[:12], version, REVISION)
            MODULE.validate_candidate_tag(version + "-" + REVISION, version, REVISION)

    def test_rc3_client_smoke_requires_exact_immutable_image_identity(self):
        inspect_data = {
            "Id": "sha256:" + "c" * 64,
            "Os": "linux",
            "Architecture": "amd64",
            "Config": {
                "Entrypoint": ["/app/entrypoint.sh"],
                "Labels": {
                    "org.opencontainers.image.version": "2.8",
                    "org.opencontainers.image.revision": "2060edf3963002236a6cc333b8f856ffffbae37c",
                    "io.hardwarestatus.component": "client",
                    "io.hardwarestatus.unifi.catalog.revision": "3e090d8a18f11a76085914bd8fa44f1c4a9b039b",
                    "io.hardwarestatus.unifi.catalog.schema_version": "2",
                    "io.hardwarestatus.unifi.catalog.sha256": "ba59930b18e88df78bef35cc51ee2ba897169fb8cdcae20465aa69878c6664fa",
                },
            },
        }
        with patch.object(SMOKE, "_inspect_image", return_value=inspect_data):
            self.assertIs(SMOKE._check_rc3_client_image("pinned-rc3"), inspect_data)
        inspect_data["Config"]["Labels"]["org.opencontainers.image.revision"] = "d" * 40
        with patch.object(SMOKE, "_inspect_image", return_value=inspect_data):
            with self.assertRaises(SMOKE.SmokeFailure):
                SMOKE._check_rc3_client_image("wrong-rc3")

    def test_ci_image_smoke_pins_rc3_and_checks_restartable_readonly_root_persistence(self):
        workflow = (
            pathlib.Path(__file__).resolve().parents[2] / ".github/workflows/ci.yml"
        ).read_text(encoding="utf-8")
        digest = "ghcr.io/404404/hardwarestatus-client@sha256:dc1bce8b55732156b1ad17b5ce3f7ae7e68a1df19bcd6788650eb826786e54cd"
        self.assertIn("RC3_CLIENT_IMAGE: " + digest, workflow)
        self.assertIn("--rc3-client-image \"" + digest + "\"", workflow)
        smoke = SMOKE_SCRIPT.read_text(encoding="utf-8")
        for argument in (
            "--read-only", "dst=/app/data", "--stats=/app/data/stats.json",
            "--state=/app/data/state-v2.json", "docker", "restart", "SERVER_DEVICE_V2_RESTART_RECOVERY=PASS",
            "RC3_CLIENT_TO_3_0_SERVER=PASS",
        ):
            self.assertIn(argument, smoke)
        self.assertIn('"SERVER_PERSISTENCE_" + key.upper() + "_SHA256_BEFORE="', smoke)
        self.assertIn('"SERVER_PERSISTENCE_" + key.upper() + "_SHA256_AFTER="', smoke)
        self.assertIn('"SERVER_PERSISTENCE_" + key.upper() + "_MTIME_NS_BEFORE="', smoke)
        self.assertIn('"SERVER_PERSISTENCE_" + key.upper() + "_MTIME_NS_AFTER="', smoke)
        self.assertNotIn('"--tmpfs", "/app/data:', smoke)
        self.assertIn('"type=volume,src=" + state_volume_name + ",dst=/app/data"', smoke)

    def test_persisted_smoke_report_requires_device_identity_and_generation(self):
        device_id = "ci-smoke-abc123"
        valid_state = {
            "version": 2,
            "devices": [{
                "device_id": device_id,
                "protocol_mode": "device_v2",
                "last_accepted_generation": 7,
                "last_seen": "2026-11-30T10:00:00Z",
            }],
        }
        valid_stats = {"servers": [{"device_id": device_id, "protocol_mode": "device_v2"}]}
        def copy_fixture(_server, _source, destination):
            value = valid_state if destination.name == "state-v2.json" else valid_stats
            destination.write_text(json.dumps(value), encoding="utf-8")
            return value

        with tempfile.TemporaryDirectory() as raw_directory:
            with patch.object(
                SMOKE, "_copy_server_persistence_file",
                side_effect=copy_fixture,
            ):
                generation = SMOKE._verify_persisted_smoke_report(
                    "server", pathlib.Path(raw_directory), device_id,
                )
        self.assertEqual(generation[0], 7)
        self.assertRegex(generation[1]["state"]["sha256"], r"^[0-9a-f]{64}$")
        self.assertGreater(generation[1]["state"]["mtime_ns"], 0)

        invalid_state = copy.deepcopy(valid_state)
        invalid_state["devices"][0]["last_accepted_generation"] = 0
        with tempfile.TemporaryDirectory() as raw_directory:
            with patch.object(
                SMOKE, "_copy_server_persistence_file", return_value=invalid_state,
            ):
                with self.assertRaises(SMOKE.SmokeFailure):
                    SMOKE._verify_persisted_smoke_report(
                        "server", pathlib.Path(raw_directory), device_id,
                    )

    def test_server_dockerfile_copies_multi_device_contract_package(self):
        dockerfile = (
            pathlib.Path(__file__).resolve().parents[2] / "Dockerfile.server"
        ).read_text(encoding="utf-8")
        self.assertIn("COPY server/contracts ./contracts", dockerfile)

    def test_client_dockerfile_copies_all_unifi_runtime_modules(self):
        dockerfile = (
            pathlib.Path(__file__).resolve().parents[2] / "Dockerfile.client"
        ).read_text(encoding="utf-8")
        for module in (
            "unifi_collector.py",
            "unifi_profile_loader.py",
            "unifi_source_registry.py",
            "unifi_raw_collector.py",
            "unifi_ssh_transport.py",
            "unifi_normalizer.py",
        ):
            self.assertIn("COPY clients/" + module + " /app/" + module, dockerfile)

    def test_client_dockerfile_sets_client_component_metadata(self):
        dockerfile = (
            pathlib.Path(__file__).resolve().parents[2] / "Dockerfile.client"
        ).read_text(encoding="utf-8")
        self.assertIn('io.hardwarestatus.component="client"', dockerfile)
        self.assertNotIn("io.hermesstatus.", dockerfile)
        for key in ("CLIENT_VERSION", "CLIENT_REVISION", "CLIENT_BUILD_TIME", "CLIENT_PROTOCOL", "UNIFI_CATALOG_REVISION", "UNIFI_CATALOG_SCHEMA_VERSION", "UNIFI_CATALOG_SHA256"):
            self.assertIn("HARDWARESTATUS_" + key + "=", dockerfile)
            self.assertNotIn("HERMESSTATUS_" + key + "=", dockerfile)
        self.assertIn("HERMES_EXPORT_ENABLED=true", dockerfile)

    def test_server_dockerfile_sets_server_component_metadata(self):
        dockerfile = (
            pathlib.Path(__file__).resolve().parents[2] / "Dockerfile.server"
        ).read_text(encoding="utf-8")
        self.assertIn('io.hardwarestatus.component="server"', dockerfile)
        self.assertIn('io.hardwarestatus.unifi.catalog.sha256="${CATALOG_SHA256}"', dockerfile)
        self.assertNotIn("io.hermesstatus.", dockerfile)

    def test_server_and_client_catalog_label_validation_accepts_v2(self):
        config = copy.deepcopy(valid_inspect()["Config"])
        labels = config["Labels"]
        revision = "b" * 40
        digest = "c" * 64
        namespace = "io.hardwarestatus"
        labels[namespace + ".unifi.catalog.revision"] = revision
        labels[namespace + ".unifi.catalog.schema_version"] = "2"
        labels[namespace + ".unifi.catalog.sha256"] = digest
        MODULE.validate_catalog_labels(config, revision=revision, schema_version=2, sha256=digest)
        legacy = copy.deepcopy(config)
        legacy["Labels"]["io.hermesstatus.unifi.catalog.sha256"] = digest
        with self.assertRaises(MODULE.ValidationError):
            MODULE.validate_catalog_labels(
                legacy, revision=revision, schema_version=2, sha256=digest, hardwarestatus_only=True
            )
        with self.assertRaises(MODULE.ValidationError):
            MODULE.validate_catalog_labels(config, revision=revision, schema_version=3, sha256=digest)

    def test_client_catalog_runtime_provenance_accepts_v2(self):
        config = copy.deepcopy(valid_inspect()["Config"])
        revision = "b" * 40
        digest = "c" * 64
        for suffix, value in (("revision", revision), ("schema_version", "2"), ("sha256", digest)):
            config["Labels"]["io.hardwarestatus.unifi.catalog." + suffix] = value
        config["Env"].extend([
            "HARDWARESTATUS_UNIFI_CATALOG_REVISION=" + revision,
            "HARDWARESTATUS_UNIFI_CATALOG_SCHEMA_VERSION=2",
            "HARDWARESTATUS_UNIFI_CATALOG_SHA256=" + digest,
        ])
        MODULE.validate_catalog_provenance(config, revision=revision, schema_version=2, sha256=digest)

    def test_3_0_rejects_legacy_image_identity_but_2_7_compat_remains(self):
        payload = valid_inspect()
        payload["Config"]["Labels"]["io.hermesstatus.component"] = "server"
        with self.assertRaisesRegex(MODULE.ValidationError, "legacy HermesStatus"):
            validate(payload)

        payload = valid_inspect()
        payload["Config"]["Labels"]["org.opencontainers.image.version"] = "2.7"
        payload["Config"]["Labels"]["io.hermesstatus.component"] = "server"
        MODULE.validate_inspect(
            payload,
            expected_title="HardwareStatus Server",
            expected_entrypoint=["/usr/local/bin/hardwarestatus-server"],
            version="2.7",
            revision=REVISION,
            created=CREATED,
            source=SOURCE,
        )

    def test_valid_metadata(self):
        result = validate(valid_inspect())
        self.assertEqual(result["revision"], REVISION)

    def test_candidate_tag_is_distinct_from_formal_product_version(self):
        MODULE.validate_candidate_tag(CANDIDATE_TAG, PRODUCT_VERSION, REVISION)
        with self.assertRaises(MODULE.ValidationError):
            MODULE.validate_candidate_tag(CANDIDATE_TAG, CANDIDATE_TAG, REVISION)

    def test_candidate_tag_must_match_full_revision_prefix(self):
        with self.assertRaises(MODULE.ValidationError):
            MODULE.validate_candidate_tag("2.5-bbbbbbbbbbbb", PRODUCT_VERSION, REVISION)

    def test_2_8_candidate_tag_is_supported(self) -> None:
        MODULE.validate_candidate_tag("2.8-" + REVISION[:12], "2.8", REVISION)

    def test_oci_version_rejects_candidate_tag(self):
        payload = valid_inspect()
        payload["Config"]["Labels"]["org.opencontainers.image.version"] = CANDIDATE_TAG
        with self.assertRaises(MODULE.ValidationError):
            validate(payload)

    def test_client_runtime_values_must_match_provenance(self):
        MODULE.validate_client_runtime(
            valid_inspect()["Config"],
            version=PRODUCT_VERSION,
            revision=REVISION,
            created=CREATED,
        )
        payload = valid_inspect()
        payload["Config"]["Env"][0] = "HERMESSTATUS_CLIENT_VERSION=" + CANDIDATE_TAG
        with self.assertRaises(MODULE.ValidationError):
            MODULE.validate_client_runtime(
                payload["Config"],
                version=PRODUCT_VERSION,
                revision=REVISION,
                created=CREATED,
            )

    def test_server_runtime_values_must_use_formal_product_version(self):
        values = MODULE.parse_server_version(
            "hardwarestatus-server 3.0 commit=" + REVISION + " built=" + CREATED + "\n"
        )
        MODULE.validate_server_runtime_values(
            values, version=PRODUCT_VERSION, revision=REVISION, created=CREATED
        )
        values["version"] = CANDIDATE_TAG
        with self.assertRaises(MODULE.ValidationError):
            MODULE.validate_server_runtime_values(
                values, version=PRODUCT_VERSION, revision=REVISION, created=CREATED
            )
        with self.assertRaises(MODULE.ValidationError):
            MODULE.parse_server_version(
                "serverstatus 3.0 commit=" + REVISION + " built=" + CREATED + "\n"
            )

    def test_component_role_mismatch_is_rejected(self):
        with self.assertRaises(MODULE.ValidationError):
            MODULE.validate_component(valid_inspect()["Config"], "client")

    def test_short_revision_is_rejected(self):
        payload = valid_inspect()
        payload["Config"]["Labels"]["org.opencontainers.image.revision"] = "abc123"
        with self.assertRaises(MODULE.ValidationError):
            validate(payload)

    def test_non_utc_created_is_rejected(self):
        payload = valid_inspect()
        payload["Config"]["Labels"]["org.opencontainers.image.created"] = "2026-07-21T08:00:00+08:00"
        with self.assertRaises(MODULE.ValidationError):
            validate(payload)

    def test_changed_entrypoint_is_rejected(self):
        payload = valid_inspect()
        payload["Config"]["Entrypoint"] = ["/bin/sh"]
        with self.assertRaises(MODULE.ValidationError):
            validate(payload)

    def test_secret_like_label_is_rejected(self):
        payload = copy.deepcopy(valid_inspect())
        payload["Config"]["Labels"]["example.password"] = "should-not-exist"
        with self.assertRaises(MODULE.ValidationError):
            validate(payload)


if __name__ == "__main__":
    unittest.main()
