"""Design-only schema and lifecycle regressions for the Tokens.ci proposal.

Requires jsonschema only in the development/test environment; it is not a
HardwareStatus runtime dependency.
"""

import json
import hashlib
from copy import deepcopy
import unittest
from pathlib import Path

import jsonschema
from jsonschema import Draft202012Validator, FormatChecker


ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "schemas" / "examples"
CONFIG_SCHEMA = json.loads((ROOT / "schemas" / "tokens-config.schema.json").read_text())
STATE_SCHEMA = json.loads((ROOT / "schemas" / "global-tokens-v1.schema.json").read_text())
API_SCHEMA = json.loads((ROOT / "schemas" / "global-tokens-api-v1.schema.json").read_text())
MODULE_SCHEMA = json.loads((ROOT / "schemas" / "global-modules-v1.schema.json").read_text())
FORMAT_CHECKER = FormatChecker()


def load_json(path):
    return json.loads(path.read_text())


def require_state_semantics(state):
    """Validate cross-field lifecycle rules that JSON Schema cannot express."""
    collector = state["collector"]
    status = collector["status"]
    snapshot = state["last_good_snapshot"]
    last_attempt = collector["last_attempt_at"]
    last_success = collector["last_success_at"]
    error = collector["last_error"]
    missing = collector["missing_fields"]

    if status == "disabled":
        assert collector["retry_not_before_at"] is None
        assert error is None and not missing
        # A disabled module is not publicly readable. Its prior last-good
        # snapshot may remain internal, but may never be rebound to another
        # configured account.
        assert (snapshot is None) == (last_success is None)
    elif status == "initial":
        assert snapshot is None
        assert last_attempt is None and last_success is None and error is None
    elif status == "available":
        assert snapshot is not None and last_attempt is not None and last_success is not None
        assert error is None and not missing
        usage_objects = [snapshot["totals"], *(row["usage"] for row in snapshot["daily_records"])]
        for row in snapshot["daily_records"]:
            for client in row["clients"]:
                usage_objects.append({"total_tokens": client["tokens"], "estimated_cost": client["estimated_cost"]})
                usage_objects.extend(
                    {"total_tokens": model["tokens"], "estimated_cost": model["estimated_cost"]}
                    for model in client["models"]
                )
        for usage in usage_objects:
            metric_fields = [
                field for field in (
                    "total_tokens", "input_tokens", "output_tokens", "cache_read_tokens",
                    "cache_write_tokens", "reasoning_tokens", "estimated_cost",
                ) if field in usage
            ]
            assert all(usage[field] is not None for field in metric_fields)
    elif status == "partial":
        assert snapshot is not None and last_attempt is not None and last_success is not None
        assert error is not None and error["code"] == "partial_data" and missing
    elif status == "stale":
        assert snapshot is not None and last_success is not None
    elif status in {"unavailable", "invalid_data"}:
        assert last_attempt is not None and error is not None
        if snapshot is None:
            assert last_success is None
        else:
            assert last_success is not None
    else:
        raise AssertionError("unhandled status: " + status)


class TokensDesignSchemasTest(unittest.TestCase):
    def setUp(self):
        self.config_validator = Draft202012Validator(CONFIG_SCHEMA, format_checker=FORMAT_CHECKER)
        self.state_validator = Draft202012Validator(STATE_SCHEMA, format_checker=FORMAT_CHECKER)
        resolver = jsonschema.RefResolver.from_schema(API_SCHEMA, store={STATE_SCHEMA["$id"]: STATE_SCHEMA})
        self.api_validator = Draft202012Validator(API_SCHEMA, resolver=resolver, format_checker=FORMAT_CHECKER)
        self.modules_validator = Draft202012Validator(MODULE_SCHEMA, format_checker=FORMAT_CHECKER)

    def assert_schema_valid(self, validator, instance):
        errors = sorted(validator.iter_errors(instance), key=lambda error: list(error.path))
        self.assertEqual([], [error.message for error in errors])

    def assert_schema_invalid(self, validator, instance):
        self.assertTrue(list(validator.iter_errors(instance)))

    def test_examples_are_valid_schema_instances_and_lifecycle_states(self):
        config_paths = sorted(EXAMPLES.glob("tokens-config-*.json"))
        state_paths = sorted(path for path in EXAMPLES.glob("global-tokens-*.json") if "-api-" not in path.name)
        self.assertEqual(2, len(config_paths))
        self.assertEqual(7, len(state_paths))

        for path in config_paths:
            with self.subTest(example=path.name):
                self.assert_schema_valid(self.config_validator, load_json(path))
        for path in state_paths:
            with self.subTest(example=path.name):
                state = load_json(path)
                self.assert_schema_valid(self.state_validator, state)
                require_state_semantics(state)
                snapshot = state["last_good_snapshot"]
                if snapshot is None:
                    self.assertIn(state["account_key"], (None, hashlib.sha256(b"https://tokens.ci\0example-user").hexdigest()))
                else:
                    key = hashlib.sha256(("https://tokens.ci\0" + snapshot["account"]["username"].lower()).encode()).hexdigest()
                    self.assertEqual(key, state["account_key"])

        for filename, validator in (
            ("global-tokens-api-initial.json", self.api_validator),
            ("global-modules-empty.json", self.modules_validator),
            ("global-modules-tokens.json", self.modules_validator),
        ):
            with self.subTest(example=filename):
                self.assert_schema_valid(validator, load_json(EXAMPLES / filename))

    def test_missing_metrics_are_not_silently_zero_filled(self):
        state = load_json(EXAMPLES / "global-tokens-available-zero.json")
        del state["last_good_snapshot"]["totals"]["reasoning_tokens"]
        self.assert_schema_invalid(self.state_validator, state)

    def test_null_is_unobserved_but_zero_is_a_valid_observation(self):
        zero_state = load_json(EXAMPLES / "global-tokens-available-zero.json")
        self.assert_schema_valid(self.state_validator, zero_state)
        self.assertEqual(0, zero_state["last_good_snapshot"]["totals"]["total_tokens"])

        partial = load_json(EXAMPLES / "global-tokens-partial-null.json")
        self.assert_schema_valid(self.state_validator, partial)
        self.assertIsNone(partial["last_good_snapshot"]["totals"]["cache_write_tokens"])
        self.assertEqual(["/stats/cacheWriteTokens"], partial["collector"]["missing_fields"])

    def test_all_parser_missing_field_paths_are_valid_in_state_and_api_schemas(self):
        # This path inventory is intentionally finite and mirrors the parser's
        # emitted JSON pointers. Go tests drive each omission through parsing,
        # API projection, persistence, and restart restore.
        missing_paths = [
            "/updatedAt",
            "/submissionFreshness/lastUpdated",
            "/submissionFreshness/isStale",
            "/user/rank",
            "/stats/totalTokens",
            "/stats/totalCost",
            "/stats/inputTokens",
            "/stats/outputTokens",
            "/stats/cacheReadTokens",
            "/stats/cacheWriteTokens",
            "/stats/reasoningTokens",
            "/contributions/1/totals/tokens",
            "/contributions/1/totals/cost",
            "/contributions/1/tokenBreakdown/input",
            "/contributions/1/tokenBreakdown/output",
            "/contributions/1/tokenBreakdown/cacheRead",
            "/contributions/1/tokenBreakdown/cacheWrite",
            "/contributions/1/tokenBreakdown/reasoning",
            "/contributions/1/clients",
            "/contributions/1/clients/0/models/0/tokens",
            "/contributions/1/clients/0/models/0/cost",
        ]
        available = load_json(EXAMPLES / "global-tokens-available-zero.json")
        api_template = load_json(EXAMPLES / "global-tokens-api-initial.json")
        for path in missing_paths:
            with self.subTest(missing_field=path):
                state = deepcopy(available)
                state["collector"]["status"] = "partial"
                state["collector"]["last_error"] = {"code": "partial_data", "occurred_at": state["collector"]["last_attempt_at"]}
                state["collector"]["missing_fields"] = [path]
                self.assert_schema_valid(self.state_validator, state)
                require_state_semantics(state)

                api = deepcopy(api_template)
                api["collector"] = deepcopy(state["collector"])
                api["last_good_snapshot"] = deepcopy(state["last_good_snapshot"])
                self.assert_schema_valid(self.api_validator, api)

        for rejected in (
            "/unknown/field",
            "/contributions/1/clients/0/models/0/secret",
            "/stats/password",
            "/submissionFreshness/token",
        ):
            with self.subTest(rejected_field=rejected):
                state = deepcopy(available)
                state["collector"]["status"] = "partial"
                state["collector"]["last_error"] = {"code": "partial_data", "occurred_at": state["collector"]["last_attempt_at"]}
                state["collector"]["missing_fields"] = [rejected]
                self.assert_schema_invalid(self.state_validator, state)

    def test_negative_metrics_and_unknown_fields_are_rejected(self):
        negative = load_json(EXAMPLES / "global-tokens-available-zero.json")
        negative["last_good_snapshot"]["totals"]["total_tokens"] = -1
        self.assert_schema_invalid(self.state_validator, negative)

        extra = load_json(EXAMPLES / "global-tokens-initial.json")
        extra["raw_upstream_payload"] = {"private": "must-not-be-persisted"}
        self.assert_schema_invalid(self.state_validator, extra)

    def test_upstream_date_ranges_remain_calendar_dates(self):
        invalid = load_json(EXAMPLES / "global-tokens-available-zero.json")
        invalid["last_good_snapshot"]["upstream_ranges"]["chart_range"]["start"] = "2026-02-30"
        self.assert_schema_invalid(self.state_validator, invalid)

        empty_history = load_json(EXAMPLES / "global-tokens-available-zero.json")
        empty_history["last_good_snapshot"]["upstream_ranges"]["date_range"] = {"start": None, "end": None}
        empty_history["last_good_snapshot"]["daily_records"] = []
        self.assert_schema_valid(self.state_validator, empty_history)

        invalid_chart = load_json(EXAMPLES / "global-tokens-available-zero.json")
        invalid_chart["last_good_snapshot"]["upstream_ranges"]["chart_range"] = {"start": None, "end": None}
        self.assert_schema_invalid(self.state_validator, invalid_chart)

    def test_account_binding_is_required_for_snapshots(self):
        state = load_json(EXAMPLES / "global-tokens-available-zero.json")
        del state["account_key"]
        self.assert_schema_invalid(self.state_validator, state)
        state = load_json(EXAMPLES / "global-tokens-available-zero.json")
        state["account_key"] = "0" * 64
        self.assert_schema_valid(self.state_validator, state)
        expected = hashlib.sha256(b"https://tokens.ci\0example-user").hexdigest()
        self.assertNotEqual(expected, state["account_key"])

    def test_api_response_rejects_unexpected_or_stale_metric_payload(self):
        response = load_json(EXAMPLES / "global-tokens-api-initial.json")
        self.assert_schema_valid(self.api_validator, response)
        response["admin_token"] = "must-not-be-public"
        self.assert_schema_invalid(self.api_validator, response)

        stale_without_snapshot = load_json(EXAMPLES / "global-tokens-api-initial.json")
        stale_without_snapshot["collector"]["status"] = "stale"
        stale_without_snapshot["last_good_snapshot"] = deepcopy(load_json(EXAMPLES / "global-tokens-available-zero.json")["last_good_snapshot"])
        # Schema validation covers shape; lifecycle semantics below ensure the
        # API does not contradict its state.
        self.assert_schema_valid(self.api_validator, stale_without_snapshot)
        with self.assertRaises(AssertionError):
            require_api_semantics(stale_without_snapshot)

    def test_enabled_config_requires_safe_username(self):
        self.assert_schema_invalid(self.config_validator, {"enabled": True})
        for username in (".", "..", "../other", "account/child", "account.", "/absolute"):
            with self.subTest(username=username):
                self.assert_schema_invalid(
                    self.config_validator,
                    {"enabled": True, "username": username},
                )
        self.assert_schema_invalid(
            self.config_validator,
            {"enabled": True, "username": "example-user", "api_url": "https://127.0.0.1/"},
        )
        self.assert_schema_invalid(
            self.config_validator,
            {"enabled": True, "username": "example-user", "read_token": "not-allowed-in-v1"},
        )

    def test_stale_threshold_must_not_be_shorter_than_poll_interval(self):
        config = load_json(EXAMPLES / "tokens-config-enabled.json")
        config["collection_interval_seconds"] = 1200
        config["stale_threshold_seconds"] = 600
        self.assert_schema_valid(self.config_validator, config)
        self.assertLess(config["stale_threshold_seconds"], config["collection_interval_seconds"])
        # The config loader must reject this valid-schema but invalid semantic pair.
        with self.assertRaises(AssertionError):
            validate_config_semantics(config)

    def test_lifecycle_contradictions_are_rejected_by_contract_checks(self):
        available_without_snapshot = load_json(EXAMPLES / "global-tokens-available-zero.json")
        available_without_snapshot["last_good_snapshot"] = None
        self.assert_schema_valid(self.state_validator, available_without_snapshot)
        with self.assertRaises(AssertionError):
            require_state_semantics(available_without_snapshot)

        partial_without_missing_evidence = load_json(EXAMPLES / "global-tokens-partial-null.json")
        partial_without_missing_evidence["collector"]["missing_fields"] = []
        partial_without_missing_evidence["collector"]["last_error"] = None
        self.assert_schema_valid(self.state_validator, partial_without_missing_evidence)
        with self.assertRaises(AssertionError):
            require_state_semantics(partial_without_missing_evidence)

    def test_disabled_module_may_retain_only_inaccessible_internal_snapshot(self):
        disabled = load_json(EXAMPLES / "global-tokens-disabled-internal.json")
        retained = load_json(EXAMPLES / "global-tokens-available-zero.json")
        disabled["collector"]["last_attempt_at"] = retained["collector"]["last_attempt_at"]
        disabled["collector"]["last_success_at"] = retained["collector"]["last_success_at"]
        disabled["last_good_snapshot"] = retained["last_good_snapshot"]
        self.assert_schema_valid(self.state_validator, disabled)
        require_state_semantics(disabled)


def validate_config_semantics(config):
    """Cross-field checks required from the future config loader."""
    if config.get("enabled"):
        assert config["stale_threshold_seconds"] >= config["collection_interval_seconds"]


def require_api_semantics(response):
    status = response["collector"]["status"]
    snapshot = response["last_good_snapshot"]
    if status == "initial":
        assert snapshot is None
    elif status in {"available", "partial"}:
        assert snapshot is not None
    elif status in {"stale", "unavailable", "invalid_data"}:
        # A not-yet-stale last-good snapshot may remain visible after a recent
        # transient error; stale responses must suppress it.
        if status == "stale":
            assert snapshot is None


if __name__ == "__main__":
    unittest.main()
