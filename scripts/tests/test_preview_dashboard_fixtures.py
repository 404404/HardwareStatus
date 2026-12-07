"""Schema and isolation tests for the offline dashboard preview fixture."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import unquote, urlparse

import jsonschema
from jsonschema import Draft202012Validator, FormatChecker


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from preview_dashboard_fixtures import generate  # noqa: E402


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def local_repository_ref(uri):
    parsed = urlparse(uri)
    if parsed.scheme == "file":
        return load_json(Path(unquote(parsed.path)))
    if parsed.scheme == "https" and parsed.netloc == "github.com" and parsed.path.startswith("/404404/HardwareStatus/"):
        relative = unquote(parsed.path.removeprefix("/404404/HardwareStatus/"))
        path = ROOT / relative
        if not path.exists() and relative.startswith("schemas/"):
            path = ROOT / "docs/migration/schema" / Path(relative).name
        return load_json(path)
    raise ValueError("preview schema tests only resolve references from the checked-out repository")


def repository_validator(path):
    schema = load_json(path)
    schema["$id"] = path.as_uri()
    resolver = jsonschema.RefResolver(
        base_uri=path.as_uri(), referrer=schema,
        handlers={"file": local_repository_ref, "https": local_repository_ref},
    )
    return Draft202012Validator(schema, resolver=resolver, format_checker=FormatChecker())


class PreviewDashboardFixtureTests(unittest.TestCase):
    def test_bundle_contains_schema_valid_synthetic_six_plus_six_and_tokens(self):
        with tempfile.TemporaryDirectory(prefix="hardwarestatus-preview-") as temporary:
            output = Path(temporary) / "fixture"
            generate(output, revision="a" * 40)
            stats = load_json(output / "json/stats.json")
            self.assertEqual("a" * 40, stats["build"]["revision"])
            servers = stats["servers"]
            physical = [device for device in servers if device.get("client_type") != "virtual"]
            virtual = [device for device in servers if device.get("client_type") == "virtual"]
            self.assertEqual(6, len(physical))
            self.assertEqual(6, len(virtual))
            self.assertEqual(12, len({device["device_id"] for device in servers}))
            self.assertGreaterEqual(len({tuple(device["configured_collectors"]) for device in physical}), 3)
            self.assertGreaterEqual(len({tuple(device["configured_collectors"]) for device in virtual}), 3)
            self.assertEqual({"tokens"}, {module["id"] for module in load_json(output / "json/global/modules.json")["modules"]})
            repository_validator(ROOT / "schemas/stats-v2.schema.json").validate(stats)

            tokens = load_json(output / "json/global/tokens.json")
            api_schema = load_json(ROOT / "schemas/global-tokens-api-v1.schema.json")
            state_schema = load_json(ROOT / "schemas/global-tokens-v1.schema.json")
            api_schema["$id"] = (ROOT / "schemas/global-tokens-api-v1.schema.json").as_uri()
            resolver = jsonschema.RefResolver.from_schema(api_schema, store={state_schema["$id"]: state_schema})
            Draft202012Validator(api_schema, resolver=resolver, format_checker=FormatChecker()).validate(tokens)
            self.assertEqual(90, len(tokens["last_good_snapshot"]["daily_records"]))
            self.assertEqual("available", tokens["collector"]["status"])
            self.assertIn("preview-demo", json.dumps(tokens))
            readme = (output / "README.md").read_text(encoding="utf-8").lower()
            self.assertIn("synthetic-only", readme)
            self.assertIn("no request to tokens.ci", readme)

    def test_generator_refuses_to_overwrite_existing_output(self):
        with tempfile.TemporaryDirectory(prefix="hardwarestatus-preview-") as temporary:
            output = Path(temporary) / "existing"
            output.mkdir()
            marker = output / "keep.txt"
            marker.write_text("user data", encoding="utf-8")
            with self.assertRaises(FileExistsError):
                generate(output)
            self.assertEqual("user data", marker.read_text(encoding="utf-8"))

    def test_generator_rejects_non_full_source_revision(self):
        with tempfile.TemporaryDirectory(prefix="hardwarestatus-preview-") as temporary:
            output = Path(temporary) / "fixture"
            with self.assertRaises(ValueError):
                generate(output, revision="not-a-full-sha")
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
