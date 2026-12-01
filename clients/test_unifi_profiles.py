import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from unifi_profile_loader import ProfileError, adapter_for_model, load_profile, validate_profile

class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.profiles = ROOT / "unifi_profiles"

    def test_schema_version_and_loads(self):
        for hint in ("udw", "ucg-max", "udm-se", "auto"):
            loaded = load_profile(self.profiles, hint)
            self.assertEqual(loaded["schema_version"], 1)
            self.assertEqual(loaded["profile_id"], "generic")
            self.assertEqual(loaded["profile_hint"], hint)

    def test_invalid_profile_hint_rejected_without_path_resolution(self):
        for hint in ("../udm-se", "UDM-SE", "udm_se", "udm--se", "a" * 65):
            with self.subTest(hint=hint), self.assertRaisesRegex(ProfileError, "invalid_profile_hint"):
                load_profile(self.profiles, hint)

    def test_profiles_contain_collection_contract_only(self):
        required = {"schema_version", "profile_id", "platform", "generic", "diagnostics", "health_policy"}
        forbidden = {"fans", "power", "storage", "cpu_model", "poe"}
        for profile_id in ("udw", "ucg-max"):
            profile = load_profile(self.profiles, profile_id)
            self.assertEqual(set(profile) - {"profile_hint"}, required)
            self.assertTrue(forbidden.isdisjoint(profile))
            profile_for_validation = dict(profile)
            profile_for_validation.pop("profile_hint")
            self.assertIs(validate_profile(profile_for_validation), profile_for_validation)
        self.assertNotIn("power", load_profile(self.profiles, "udw"))
        self.assertEqual(load_profile(self.profiles, "udw")["diagnostics"]["hwmon"]["source"], "linux.sensors_json")

    def test_profiles_preserve_collector_sources(self):
        ucg = load_profile(self.profiles, "ucg-max")
        self.assertEqual(ucg["diagnostics"]["hwmon"]["source"], "linux.sensors_json")
        self.assertNotIn("expected_name", ucg["diagnostics"]["hwmon"])

    def test_optional_adapter_selection_requires_catalog_canonical_identity(self):
        self.assertEqual(adapter_for_model({"canonical_sku": "UDW"}), {
            "expected_hwmon_name": None, "hardware_cache": True, "ssd_filesystem": True,
        })
        self.assertEqual(adapter_for_model({"canonical_sku": "UCG-Max"})["expected_hwmon_name"], "lm63")
        self.assertEqual(adapter_for_model({"canonical_sku": "UDM-SE"}), {
            "expected_hwmon_name": None, "hardware_cache": False, "ssd_filesystem": True,
        })
        self.assertIsNone(adapter_for_model({"display_name": "UDW"}))

    def test_unknown_source_rejected(self):
        profile = copy.deepcopy(load_profile(self.profiles, "udw"))
        profile.pop("profile_hint")
        profile["generic"]["memory"]["source"] = "arbitrary_shell"
        with self.assertRaisesRegex(ProfileError, "unknown source"):
            validate_profile(profile)

    def test_static_capability_fields_are_rejected(self):
        profile = copy.deepcopy(load_profile(self.profiles, "udw"))
        profile.pop("profile_hint")
        profile["storage"] = {}
        with self.assertRaisesRegex(ProfileError, "unexpected or missing root profile fields"):
            validate_profile(profile)

    def test_no_arbitrary_command_field(self):
        profile = copy.deepcopy(load_profile(self.profiles, "udw"))
        profile.pop("profile_hint")
        profile["generic"]["uptime"]["command"] = "id"
        with self.assertRaisesRegex(ProfileError, "invalid source definition"):
            validate_profile(profile)

    def test_fixtures_have_no_secret_fields(self):
        forbidden = ("password", "authorization", "opentoken", "private_key", "credential")
        for path in (ROOT / "unifi_fixtures").glob("*.json"):
            self.assertFalse(any(word in path.read_text(encoding="utf-8").lower() for word in forbidden), path.name)
