import importlib.util
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts/tests"))
from candidate_tag_contract import RELEASE_COMPONENTS, build_candidate_tag
from client_compatibility_contract import CLIENT_3_0_1
import client_image_smoke
from component_release_source import (
    PRE_TOKENS_3_0_BASE,
    ReleaseSourceError,
    changed_paths_since,
    validate_changed_paths,
)
from test_candidate_publish_state import normalize_github_trigger_key, parse_workflow
from validate_candidate_images import QualificationError, validate_component_scope


WORKFLOW_PATH = ROOT / ".github/workflows/publish-hardwarestatus-component-candidate.yml"
LEGACY_WORKFLOW_PATH = ROOT / ".github/workflows/publish-hardwarestatus-3.0-candidate.yml"
SHA = "0123456789abcdef0123456789abcdef01234567"


class ComponentCandidateReleaseContractTests(unittest.TestCase):
    def test_yaml_11_trigger_key_is_normalized_across_parser_implementations(self):
        self.assertEqual(
            normalize_github_trigger_key({True: {"workflow_dispatch": {}}}),
            {"on": {"workflow_dispatch": {}}},
        )
        self.assertEqual(
            normalize_github_trigger_key({"true": {"workflow_dispatch": {}}}),
            {"on": {"workflow_dispatch": {}}},
        )

    def test_release_lines_have_fixed_authorized_components(self):
        self.assertEqual(RELEASE_COMPONENTS["3.0.1"], ("server", "client"))
        self.assertEqual(RELEASE_COMPONENTS["3.1"], ("server",))
        self.assertEqual(validate_component_scope("3.0.1", "server-client"), ("server", "client"))
        self.assertEqual(validate_component_scope("3.1", "server"), ("server",))

    def test_callers_cannot_change_release_component_set(self):
        for version, components in (
            ("3.0.1", "server"),
            ("3.1", "server-client"),
            ("3.2", "server"),
            ("3.1", "client"),
        ):
            with self.subTest(version=version, components=components), self.assertRaises(QualificationError):
                validate_component_scope(version, components)

    def test_new_candidate_tags_require_the_exact_full_source_sha(self):
        self.assertEqual(build_candidate_tag("3.0.1", SHA), "3.0.1-" + SHA)
        self.assertEqual(build_candidate_tag("3.1", SHA), "3.1-" + SHA)
        with self.assertRaises(ValueError):
            build_candidate_tag("3.1", SHA[:12])

    def test_dispatch_is_trusted_branch_only_and_has_no_component_override(self):
        workflow = parse_workflow(WORKFLOW_PATH)
        dispatch = workflow["on"]["workflow_dispatch"]["inputs"]
        self.assertEqual(dispatch["release_line"]["type"], "choice")
        self.assertEqual(set(dispatch["release_line"]["options"]), {"3.0.1", "3.1"})
        self.assertNotIn("components", dispatch)
        for job in workflow["jobs"].values():
            self.assertIn("github.ref == 'refs/heads/3.0'", job.get("if", ""))

    def test_registry_write_permission_is_confined_to_approved_publish_job(self):
        workflow = parse_workflow(WORKFLOW_PATH)
        jobs = workflow["jobs"]
        self.assertEqual(jobs["publish"]["permissions"]["packages"], "write")
        self.assertEqual(jobs["published-image-validation"]["permissions"]["packages"], "read")
        for job_name in ("source", "catalog", "validate"):
            self.assertNotEqual(jobs[job_name].get("permissions", {}).get("packages"), "write")
        self.assertEqual(jobs["publish"]["environment"]["name"], "hardwarestatus-3.0-candidate-publish")
        self.assertIn("needs.validate.result == 'success'", jobs["publish"]["if"])

    def test_output_contract_is_digest_pinned_and_component_aware(self):
        workflow = parse_workflow(WORKFLOW_PATH)
        publish = workflow["jobs"]["publish"]
        validate = workflow["jobs"]["published-image-validation"]
        self.assertEqual(publish["outputs"]["server_digest"], "${{ steps.verify.outputs.SERVER_DIGEST }}")
        self.assertEqual(publish["outputs"]["client_digest"], "${{ steps.verify.outputs.CLIENT_DIGEST }}")
        step_names = {step.get("name"): step for step in publish["steps"]}
        verify = step_names["Verify every authorized immutable Registry manifest"]
        self.assertEqual(verify.get("id"), "verify")
        verify_command = verify.get("run", "")
        self.assertIn("candidate_publish_state.py verify", verify_command)
        validation_text = "\n".join(step.get("run", "") for step in validate["steps"])
        workflow_text = WORKFLOW_PATH.read_text(encoding="utf-8")
        self.assertIn("^sha256:[0-9a-f]{64}$", validation_text)
        self.assertIn("@${{ needs.publish.outputs.server_digest }}", workflow_text)
        self.assertIn("validate_candidate_images.py", validation_text)
        self.assertIn("--reference-mode registry-digest", validation_text)
        self.assertIn("needs: [source, catalog, publish]", workflow_text)

    def test_server_only_published_validation_uses_fixed_3_0_client_compatibility(self):
        validator = (ROOT / "scripts/validate_candidate_images.py").read_text(encoding="utf-8")
        smoke = (ROOT / "scripts/client_image_smoke.py").read_text(encoding="utf-8")
        self.assertIn("BASELINE_3_0_CLIENT_IMAGE", validator)
        self.assertIn("BASELINE_3_0_CLIENT_REVISION", validator)
        self.assertIn("BASELINE_3_0_CLIENT", smoke)
        self.assertIn("client-baseline-3-0", smoke)
        self.assertIn("validate_component_scope(args.version, args.components)", validator)

    def test_3_1_client_compatibility_contract_is_exact_and_trusted(self):
        self.assertEqual(CLIENT_3_0_1["image"],
                         "ghcr.io/404404/hardwarestatus-client@sha256:b56ed25cb1fff2ba99d872fad2f9788fcdf654b17dced24cb7cd985f175c390c")
        self.assertEqual(CLIENT_3_0_1["index_digest"], "sha256:b56ed25cb1fff2ba99d872fad2f9788fcdf654b17dced24cb7cd985f175c390c")
        self.assertEqual(CLIENT_3_0_1["amd64_manifest_digest"], "sha256:c4befdb1dbf21c7976a79ffa8a092614650b01030fd058bdb531975622609e8f")
        self.assertEqual(CLIENT_3_0_1["config_id"], "sha256:dd7f91327bb53dce730468002584b8eb3c748e0bc69c714db57b80577605b881")
        self.assertEqual(CLIENT_3_0_1["version"], "3.0.1")
        self.assertEqual(CLIENT_3_0_1["revision"], "f1c968be3eda7fb932197acf1e7b86d9f01bfbf9")
        self.assertEqual(CLIENT_3_0_1["catalog_revision"], "1387116c9daa723ef29c7dee6164ee27b696e147")
        self.assertEqual(CLIENT_3_0_1["catalog_schema_version"], 2)
        self.assertEqual(CLIENT_3_0_1["catalog_sha256"], "dda1aaef0664afbb29101a3a67ad22b9c19ebc1fc34e9b5a58a94cfcd27fcdc6")

    def test_required_pr_images_job_runs_real_fixed_3_0_1_store_identity_gate(self):
        workflow = parse_workflow(ROOT / ".github/workflows/ci.yml")
        steps = workflow["jobs"]["images"]["steps"]
        names = {step.get("name"): step for step in steps}
        pull = names["Pull the fixed 3.0.1 Client for Docker image-store identity qualification"]
        verify = names["Verify fixed Client index, platform manifest, and config in the active image store"]
        self.assertIn(CLIENT_3_0_1["image"], pull.get("env", {}).get("CLIENT_3_0_1_IMAGE", ""))
        self.assertEqual(verify["run"], "python3 scripts/verify_fixed_3_0_1_client_identity.py")
        self.assertLess(steps.index(pull), steps.index(verify))

    def test_3_1_manifest_to_config_chain_is_verified_and_fails_closed(self):
        payload = [{
            "Descriptor": {
                "mediaType": "application/vnd.oci.image.manifest.v1+json",
                "digest": CLIENT_3_0_1["amd64_manifest_digest"],
                "platform": {"architecture": "amd64", "os": "linux"},
            },
            "OCIManifest": {"config": {
                "mediaType": "application/vnd.oci.image.config.v1+json",
                "digest": CLIENT_3_0_1["config_id"],
            }},
        }]
        with patch.object(client_image_smoke, "_run", return_value=SimpleNamespace(stdout=json.dumps(payload))) as run:
            identity = client_image_smoke._verify_fixed_3_0_1_registry_identity(CLIENT_3_0_1["image"])
            self.assertEqual(identity["config_id"], CLIENT_3_0_1["config_id"])
            self.assertEqual(run.call_args.args[0][:4], ["docker", "manifest", "inspect", "--verbose"])
        payload[0]["OCIManifest"]["config"]["digest"] = "sha256:" + "0" * 64
        with patch.object(client_image_smoke, "_run", return_value=SimpleNamespace(stdout=json.dumps(payload))):
            with self.assertRaisesRegex(client_image_smoke.SmokeFailure, "manifest/config identity"):
                client_image_smoke._verify_fixed_3_0_1_registry_identity(CLIENT_3_0_1["image"])
        with patch.object(client_image_smoke, "_run") as run:
            with self.assertRaisesRegex(client_image_smoke.SmokeFailure, "trusted immutable Client index"):
                client_image_smoke._verify_fixed_3_0_1_registry_identity(CLIENT_3_0_1["image"].replace("b56ed25", "0000000"))
            run.assert_not_called()

    def _local_identity_fixture(self, store_type):
        expected = CLIENT_3_0_1
        if store_type == "classic":
            image_id = expected["config_id"]
            descriptor = None
            default_descriptor = None
        else:
            image_id = expected["amd64_manifest_digest"]
            descriptor = {
                "digest": expected["amd64_manifest_digest"],
                "mediaType": "application/vnd.oci.image.manifest.v1+json",
                "platform": {"os": "linux", "architecture": "amd64"},
            }
            default_descriptor = {
                "digest": expected["index_digest"],
                "mediaType": "application/vnd.oci.image.index.v1+json",
            }
        common = {
            "Id": image_id,
            "RepoDigests": [expected["image"]],
            "Os": "linux",
            "Architecture": "amd64",
        }
        default_inspected = dict(common)
        platform_inspected = dict(common)
        if default_descriptor is not None:
            default_inspected["Descriptor"] = default_descriptor
            default_inspected["Id"] = expected["index_digest"]
        if descriptor is not None:
            platform_inspected["Descriptor"] = descriptor
        store = {"store_type": store_type}
        registry = {
            "index_digest": expected["index_digest"],
            "amd64_manifest_digest": expected["amd64_manifest_digest"],
            "config_id": expected["config_id"],
            "platform": "linux/amd64",
        }
        return default_inspected, platform_inspected, store, registry

    def test_3_1_local_identity_supports_classic_and_containerd_image_stores(self):
        for store_type in ("classic", "containerd"):
            with self.subTest(store_type=store_type):
                default_inspected, platform_inspected, store, registry = self._local_identity_fixture(store_type)
                client_image_smoke._validate_fixed_3_0_1_local_identity(
                    CLIENT_3_0_1["image"], default_inspected, platform_inspected,
                    store, registry, CLIENT_3_0_1["config_id"],
                )

    def test_3_1_local_identity_rejects_wrong_index_manifest_config_platform_and_missing_metadata(self):
        base_default, base, store, registry = self._local_identity_fixture("containerd")
        cases = []

        wrong_repo_digest = dict(base, RepoDigests=["ghcr.io/404404/hardwarestatus-client@sha256:" + "0" * 64])
        cases.append(("wrong index", wrong_repo_digest, base, store, registry, CLIENT_3_0_1["config_id"], "Registry index"))

        wrong_manifest = json.loads(json.dumps(base))
        wrong_manifest["Descriptor"]["digest"] = "sha256:" + "0" * 64
        cases.append(("wrong manifest", base_default, wrong_manifest, store, registry, CLIENT_3_0_1["config_id"], "platform descriptor"))

        wrong_platform = json.loads(json.dumps(base))
        wrong_platform["Descriptor"]["platform"]["architecture"] = "arm64"
        cases.append(("wrong platform", base_default, wrong_platform, store, registry, CLIENT_3_0_1["config_id"], "platform descriptor"))

        cases.append(("wrong config", base_default, base, store, registry, "sha256:" + "0" * 64, "config blob"))
        no_repo_digests = {key: value for key, value in base.items() if key != "RepoDigests"}
        cases.append(("missing RepoDigests", base_default, no_repo_digests, store, registry, CLIENT_3_0_1["config_id"], "Registry index"))
        no_descriptor = {key: value for key, value in base.items() if key != "Descriptor"}
        cases.append(("missing descriptor", base_default, no_descriptor, store, registry, CLIENT_3_0_1["config_id"], "descriptor metadata"))
        cases.append(("missing platform", base_default, dict(base, Os=None), store, registry, CLIENT_3_0_1["config_id"], "platform is not linux/amd64"))
        cases.append(("wrong Registry config", base_default, base, store, dict(registry, config_id="sha256:" + "0" * 64), CLIENT_3_0_1["config_id"], "Registry identity"))

        for name, default_inspected, platform_inspected, active_store, chain, local_config, message in cases:
            with self.subTest(case=name), self.assertRaisesRegex(client_image_smoke.SmokeFailure, message):
                client_image_smoke._validate_fixed_3_0_1_local_identity(
                    CLIENT_3_0_1["image"], default_inspected, platform_inspected,
                    active_store, chain, local_config,
                )
        with self.assertRaisesRegex(client_image_smoke.SmokeFailure, "trusted immutable Client index"):
            default_inspected, platform_inspected, store, registry = self._local_identity_fixture("containerd")
            client_image_smoke._validate_fixed_3_0_1_local_identity(
                CLIENT_3_0_1["image"].replace("b56ed25", "0000000"),
                default_inspected, platform_inspected, store, registry, CLIENT_3_0_1["config_id"],
            )

    def test_3_1_local_identity_rejects_untrusted_docker_id_and_unknown_store(self):
        default_inspected, platform_inspected, store, registry = self._local_identity_fixture("containerd")
        platform_inspected["Id"] = "sha256:" + "0" * 64
        with self.assertRaisesRegex(client_image_smoke.SmokeFailure, "outside the trusted identity chain"):
            client_image_smoke._validate_fixed_3_0_1_local_identity(
                CLIENT_3_0_1["image"], default_inspected, platform_inspected,
                store, registry, CLIENT_3_0_1["config_id"],
            )
        default_inspected, platform_inspected, _, registry = self._local_identity_fixture("containerd")
        with self.assertRaisesRegex(client_image_smoke.SmokeFailure, "unknown or unsupported"):
            client_image_smoke._validate_fixed_3_0_1_local_identity(
                CLIENT_3_0_1["image"], default_inspected, platform_inspected,
                {"store_type": "unknown"}, registry, CLIENT_3_0_1["config_id"],
            )

    def test_3_1_containerd_image_ids_must_match_their_descriptors(self):
        default_inspected, platform_inspected, store, registry = self._local_identity_fixture("containerd")
        default_inspected["Id"] = CLIENT_3_0_1["config_id"]
        with self.assertRaisesRegex(client_image_smoke.SmokeFailure, "default image ID conflicts"):
            client_image_smoke._validate_fixed_3_0_1_local_identity(
                CLIENT_3_0_1["image"], default_inspected, platform_inspected,
                store, registry, CLIENT_3_0_1["config_id"],
            )
        default_inspected, platform_inspected, store, registry = self._local_identity_fixture("containerd")
        platform_inspected["Id"] = CLIENT_3_0_1["index_digest"]
        with self.assertRaisesRegex(client_image_smoke.SmokeFailure, "platform descriptor"):
            client_image_smoke._validate_fixed_3_0_1_local_identity(
                CLIENT_3_0_1["image"], default_inspected, platform_inspected,
                store, registry, CLIENT_3_0_1["config_id"],
            )

    def test_3_1_registry_identity_accepts_docker_schema2_manifest_media_types(self):
        payload = [{
            "Descriptor": {
                "mediaType": "application/vnd.docker.distribution.manifest.v2+json",
                "digest": CLIENT_3_0_1["amd64_manifest_digest"],
                "platform": {"architecture": "amd64", "os": "linux"},
            },
            "SchemaV2Manifest": {"config": {
                "mediaType": "application/vnd.docker.container.image.v1+json",
                "digest": CLIENT_3_0_1["config_id"],
            }},
        }]
        with patch.object(client_image_smoke, "_run", return_value=SimpleNamespace(stdout=json.dumps(payload))):
            client_image_smoke._verify_fixed_3_0_1_registry_identity(CLIENT_3_0_1["image"])

    def test_3_1_publisher_pulls_fixed_3_0_1_client_before_and_after_publish(self):
        workflow = parse_workflow(WORKFLOW_PATH)
        digest = CLIENT_3_0_1["index_digest"]
        validate_steps = workflow["jobs"]["validate"]["steps"]
        post_steps = workflow["jobs"]["published-image-validation"]["steps"]
        validate_pull = next(step for step in validate_steps if step.get("name") == "Pull fixed prior Client compatibility images")
        published_pull = next(step for step in post_steps if step.get("name") == "Pull only exact immutable candidate digests")
        self.assertIn(digest, validate_pull["run"])
        self.assertIn("RELEASE_LINE", validate_pull.get("env", {}))
        self.assertIn(digest, published_pull["run"])
        self.assertIn("RELEASE_LINE", published_pull.get("env", {}))
        self.assertNotIn("client_image", workflow["on"]["workflow_dispatch"]["inputs"])

    def test_3_1_smoke_command_is_fixed_client_and_retains_server_catalog(self):
        from validate_candidate_images import build_3_1_client_compatibility_smoke
        from argparse import Namespace

        args = Namespace(
            version="3.1", components="server", server_image="server@sha256:" + "1" * 64,
            revision="a" * 40, catalog_revision=CLIENT_3_0_1["catalog_revision"],
            catalog_schema_version=2, catalog_sha256=CLIENT_3_0_1["catalog_sha256"],
        )
        command = build_3_1_client_compatibility_smoke(pathlib.Path("scripts"), args, pathlib.Path("out"))
        self.assertIn(CLIENT_3_0_1["image"], command)
        self.assertIn("--client-baseline-3-0-1", command)
        self.assertIn(CLIENT_3_0_1["revision"], command)
        self.assertIn("hardwarestatus-client-runtime-3.0.1.json", command[-1])
        self.assertNotIn("--client-image", command[command.index("--client-image") + 1:])

    def test_3_1_validate_runs_existing_3_0_and_rc3_smoke_before_fixed_3_0_1_smoke(self):
        validator = (ROOT / "scripts/validate_candidate_images.py").read_text(encoding="utf-8")
        base_smoke = validator.index('_run("authenticated-device-v2-and-rc3-smoke", smoke)')
        fixed_smoke = validator.index('"authenticated-device-v2-3.0.1-client-compatibility-smoke"')
        self.assertLess(base_smoke, fixed_smoke)
        self.assertIn('if args.components == "server" and args.version == "3.1":', validator)
        self.assertIn('"--client-baseline-3-0"', validator)
        self.assertIn('"--client-baseline-3-0-1"', validator)

    def test_historical_3_0_publisher_remains_unchanged(self):
        self.assertTrue(LEGACY_WORKFLOW_PATH.is_file())
        legacy = parse_workflow(LEGACY_WORKFLOW_PATH)
        self.assertEqual(legacy["name"], "Publish HardwareStatus 3.0 Candidate")
        self.assertEqual(legacy["on"]["workflow_dispatch"]["inputs"].keys(), {"source_sha"})
        self.assertIn("VERSION=3.0", LEGACY_WORKFLOW_PATH.read_text(encoding="utf-8"))

    def test_3_0_1_source_is_bound_to_pre_tokens_baseline_and_narrow_allowlist(self):
        validate_changed_paths(
            "3.0.1",
            PRE_TOKENS_3_0_BASE,
            [
                "scripts/tests/test_busybox_security_floor.py",
                "CHANGELOG.md",
                "docs/RELEASE_3_0_1_SECURITY.md",
            ],
        )
        with self.assertRaisesRegex(ReleaseSourceError, "baseline"):
            validate_changed_paths("3.0.1", "a" * 40, ["scripts/tests/test_busybox_security_floor.py"])
        for changed in (
            "server/tokens_collector.go",
            "server/app.go",
            "web/js/app.js",
            "clients/client-linux.py",
            "Dockerfile.server",
            ".github/workflows/ci.yml",
        ):
            with self.subTest(changed=changed), self.assertRaisesRegex(ReleaseSourceError, "allowlist"):
                validate_changed_paths(
                    "3.0.1",
                    PRE_TOKENS_3_0_BASE,
                    ["scripts/tests/test_busybox_security_floor.py", changed],
                )
        with self.assertRaisesRegex(ReleaseSourceError, "regression"):
            validate_changed_paths("3.0.1", PRE_TOKENS_3_0_BASE, ["CHANGELOG.md"])

    def test_3_1_policy_allows_tokens_source_without_weakening_3_0_1(self):
        validate_changed_paths("3.1", "", ["server/tokens_collector.go", "web/js/app.js"])
        with self.assertRaises(ReleaseSourceError):
            validate_changed_paths(
                "3.0.1", PRE_TOKENS_3_0_BASE,
                ["scripts/tests/test_busybox_security_floor.py", "server/tokens_collector.go"],
            )

    def test_release_source_path_inspection_requires_ancestry(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = pathlib.Path(directory)

            def git(*args):
                return subprocess.run(
                    ["git", "-C", str(repo), *args],
                    check=True,
                    capture_output=True,
                    text=True,
                ).stdout.strip()

            git("init", "-q")
            git("config", "user.name", "Contract Test")
            git("config", "user.email", "contract@example.invalid")
            (repo / "base.txt").write_text("base\n", encoding="utf-8")
            git("add", "base.txt")
            git("commit", "-m", "base")
            baseline = git("rev-parse", "HEAD")
            (repo / "allowed.txt").write_text("maintenance\n", encoding="utf-8")
            git("add", "allowed.txt")
            git("commit", "-m", "maintenance")
            source = git("rev-parse", "HEAD")
            self.assertEqual(changed_paths_since(repo, baseline, source), ["allowed.txt"])
            git("checkout", "--orphan", "unrelated")
            (repo / "unrelated.txt").write_text("unrelated\n", encoding="utf-8")
            git("add", "unrelated.txt")
            git("commit", "-m", "unrelated")
            unrelated = git("rev-parse", "HEAD")
            with self.assertRaisesRegex(ReleaseSourceError, "not descended"):
                changed_paths_since(repo, baseline, unrelated)

    def test_release_source_path_inspection_rejects_symlinks_and_deleted_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = pathlib.Path(directory)

            def git(*args):
                return subprocess.run(
                    ["git", "-C", str(repo), *args],
                    check=True,
                    capture_output=True,
                    text=True,
                ).stdout.strip()

            git("init", "-q")
            git("config", "user.name", "Contract Test")
            git("config", "user.email", "contract@example.invalid")
            (repo / "allowed.txt").write_text("base\n", encoding="utf-8")
            git("add", "allowed.txt")
            git("commit", "-m", "base")
            baseline = git("rev-parse", "HEAD")
            (repo / "allowed.txt").unlink()
            (repo / "allowed.txt").symlink_to("/etc/passwd")
            git("add", "--all")
            git("commit", "-m", "replace allowed file with symlink")
            symlink_source = git("rev-parse", "HEAD")
            with self.assertRaisesRegex(ReleaseSourceError, "regular files"):
                changed_paths_since(repo, baseline, symlink_source)
            git("rm", "allowed.txt")
            git("commit", "-m", "delete allowed path")
            deleted_source = git("rev-parse", "HEAD")
            with self.assertRaisesRegex(ReleaseSourceError, "exist as regular files"):
                changed_paths_since(repo, baseline, deleted_source)

    def test_component_workflow_uses_workflow_revision_tools_not_candidate_copies(self):
        workflow = parse_workflow(WORKFLOW_PATH)
        jobs = workflow["jobs"]
        for job_name in ("source", "catalog", "validate", "publish", "published-image-validation"):
            with self.subTest(job=job_name):
                checkout_steps = [
                    step for step in jobs[job_name]["steps"]
                    if step.get("uses", "").startswith("actions/checkout@")
                ]
                trusted_root = [
                    step for step in checkout_steps
                    if step.get("with", {}).get("ref") == "${{ github.sha }}"
                    and "path" not in step.get("with", {})
                ]
                self.assertEqual(len(trusted_root), 1)
        source_text = WORKFLOW_PATH.read_text(encoding="utf-8")
        self.assertIn("python3 scripts/component_release_source.py", source_text)
        self.assertIn("python3 scripts/acquire_unifi_catalog.py", source_text)
        self.assertNotIn("python3 source/scripts/acquire_unifi_catalog.py", source_text)
        self.assertIn('lock_path.is_symlink() or not lock_path.is_file()', source_text)
        self.assertIn("python3 scripts/candidate_publish_state.py plan", source_text)
        self.assertIn("python3 scripts/candidate_publish_state.py verify", source_text)
        self.assertIn("python3 scripts/validate_candidate_images.py", source_text)
        self.assertNotIn("python3 source/scripts/validate_candidate_images.py", source_text)

    def test_validate_installs_fixed_jsonschema_before_candidate_script_tests(self):
        workflow = parse_workflow(WORKFLOW_PATH)
        steps = workflow["jobs"]["validate"]["steps"]
        install = next(step for step in steps if step.get("name") == "Install the pinned JSON Schema test dependency")
        tests = next(step for step in steps if step.get("name") == "Run Python Client and repository contracts")
        self.assertIn('"jsonschema==4.25.1"', install["run"])
        self.assertLess(steps.index(install), steps.index(tests))
        self.assertIn("python3 -m unittest discover -s scripts/tests", tests["run"])


if __name__ == "__main__":
    unittest.main()
