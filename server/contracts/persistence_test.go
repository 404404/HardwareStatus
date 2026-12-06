package contracts

import (
	"encoding/json"
	"testing"
)

func TestPersistenceV2RestoreIsNonOnlineAndFreshnessReset(t *testing.T) {
	snapshot, err := DecodePersistenceV2(fixture(t, "valid", "persistence-v2.json"))
	if err != nil {
		t.Fatal(err)
	}
	registry, err := DecodeRegistry(fixture(t, "valid", "registry-single.json"), fixtureNow)
	if err != nil {
		t.Fatal(err)
	}
	restored := RestorePersistenceMock(*snapshot, *registry)
	state := restored["device-alpha"]
	if state.Status != "offline" || !state.Stale || state.LastAcceptedGeneration != 7 {
		t.Fatalf("restored state became fresh/online: %#v", state)
	}

	disabled := *registry
	disabled.Devices = append([]RegistryDevice(nil), registry.Devices...)
	disabled.Devices[0].Enabled = boolPointer(false)
	if state := RestorePersistenceMock(*snapshot, disabled)["device-alpha"]; state.Status != "disabled" {
		t.Fatalf("registry disabled state did not win: %#v", state)
	}

	removed := *registry
	removed.Devices = nil
	if restored := RestorePersistenceMock(*snapshot, removed); len(restored) != 0 {
		t.Fatalf("removed device was auto-registered: %#v", restored)
	}
}

func TestPersistenceV1MigrationExplicitBindingsOrphansAndCollision(t *testing.T) {
	var migration struct {
		Source   LegacyPersistenceV1        `json:"source"`
		Bindings []LegacyPersistenceBinding `json:"bindings"`
	}
	if err := json.Unmarshal(
		fixture(t, "valid", "persistence-migration-v1-v2.json"), &migration,
	); err != nil {
		t.Fatal(err)
	}
	registry, err := DecodeRegistry(fixture(t, "valid", "registry-single.json"), fixtureNow)
	if err != nil {
		t.Fatal(err)
	}
	snapshot, err := MigratePersistenceV1(migration.Source, migration.Bindings, *registry, fixtureNow)
	if err != nil {
		t.Fatal(err)
	}
	if len(snapshot.Devices) != 1 || len(snapshot.OrphanedDevices) != 1 ||
		snapshot.OrphanedDevices[0].Reason != "unmatched_v1" {
		t.Fatalf("unmatched migration was not retained as orphan: %#v", snapshot)
	}
	if restored := RestorePersistenceMock(snapshot, *registry)["device-alpha"]; restored.Status != "offline" || !restored.Stale {
		t.Fatalf("migrated device became online/fresh: %#v", restored)
	}

	if _, err := MigratePersistenceV1(
		migration.Source, []LegacyPersistenceBinding{
			{Source: migration.Source.Servers[0], DeviceID: "device-alpha"},
			{Source: migration.Source.Servers[1], DeviceID: "device-alpha"},
		},
		*registry, fixtureNow,
	); err == nil {
		t.Fatal("ambiguous collision was accepted")
	}

	snapshot, err = MigratePersistenceV1(
		migration.Source, []LegacyPersistenceBinding{{
			Source: migration.Source.Servers[0], DeviceID: "device-removed",
		}}, *registry, fixtureNow,
	)
	if err != nil {
		t.Fatal(err)
	}
	if len(snapshot.OrphanedDevices) != 2 || snapshot.OrphanedDevices[0].Reason != "removed_device" {
		t.Fatalf("removed device was not retained: %#v", snapshot.OrphanedDevices)
	}
}

func TestPersistenceRejectsCorruptVersion(t *testing.T) {
	if _, err := DecodePersistenceV2(
		fixture(t, "invalid", "persistence-corrupt-version.json"),
	); err == nil {
		t.Fatal("corrupt persistence version was accepted")
	}
	if _, err := DecodePersistenceV1(
		[]byte(`{"servers":[],"unexpected":true}`),
	); err == nil {
		t.Fatal("v1 persistence with an unknown field was accepted")
	}
}

func TestPersistenceAllowsUniFiDomainAndRejectsUnknownDomains(t *testing.T) {
	snapshot, err := DecodePersistenceV2(fixture(t, "valid", "persistence-v2.json"))
	if err != nil {
		t.Fatal(err)
	}
	snapshot.Devices[0].Domains["unifi"] = json.RawMessage(`{"configured":false}`)
	if err := ValidatePersistenceV2(snapshot); err != nil {
		t.Fatalf("UniFi persistence domain was rejected: %v", err)
	}
	snapshot.Devices[0].Domains["unifi_command"] = json.RawMessage(`{}`)
	if err := ValidatePersistenceV2(snapshot); err == nil {
		t.Fatal("unknown persistence domain was accepted")
	}
}

func TestPersistenceAcceptsVirtualContextWithIndependentCollectors(t *testing.T) {
	snapshot, err := DecodePersistenceV2(fixture(t, "valid", "persistence-v2.json"))
	if err != nil {
		t.Fatal(err)
	}
	context := CollectionContext{
		ClientType: "virtual", ExecutionLocation: "rs820-preview",
		Collectors: map[string]CollectionSourceContext{
			"unifi":    {TargetID: "udm-site-8", Sources: []string{"remote_api"}},
			"lucky":    {TargetID: "lucky-site-8", Sources: []string{"remote_api"}},
			"easytier": {TargetID: "pc-site-8", Sources: []string{"push"}},
		},
	}
	raw, err := json.Marshal(context)
	if err != nil {
		t.Fatal(err)
	}
	snapshot.Devices[0].RuntimeObservations["collection_context"] = raw
	if err := ValidatePersistenceV2(snapshot); err != nil {
		t.Fatalf("multi-collector Virtual context was rejected from persistence: %v", err)
	}
}

func TestPersistenceRequestDigestIsCanonicalAndBounded(t *testing.T) {
	snapshot, err := DecodePersistenceV2(fixture(t, "valid", "persistence-v2.json"))
	if err != nil {
		t.Fatal(err)
	}
	snapshot.Devices[0].RuntimeObservations["last_request_digest"] =
		json.RawMessage(`"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"`)
	if err := ValidatePersistenceV2(snapshot); err != nil {
		t.Fatalf("canonical request digest was rejected: %v", err)
	}
	snapshot.Devices[0].RuntimeObservations["last_request_digest"] =
		json.RawMessage(`"AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"`)
	if err := ValidatePersistenceV2(snapshot); err == nil {
		t.Fatal("non-canonical uppercase request digest was accepted")
	}
	snapshot.Devices[0].RuntimeObservations["last_request_digest"] =
		json.RawMessage(`"aaaa"`)
	if err := ValidatePersistenceV2(snapshot); err == nil {
		t.Fatal("short request digest was accepted")
	}
}

func TestPersistenceV1FourDeviceFixtureMigratesByExplicitSource(t *testing.T) {
	legacy, err := DecodePersistenceV1(fixture(t, "valid", "persistence-v1-four.json"))
	if err != nil {
		t.Fatal(err)
	}
	registry, err := DecodeRegistry(fixture(t, "valid", "registry-four.json"), fixtureNow)
	if err != nil {
		t.Fatal(err)
	}
	bindings := make([]LegacyPersistenceBinding, 0, len(registry.Devices))
	for index, device := range registry.Devices {
		bindings = append(bindings, LegacyPersistenceBinding{
			Source: legacy.Servers[index], DeviceID: device.ID,
		})
	}
	snapshot, err := MigratePersistenceV1(*legacy, bindings, *registry, fixtureNow)
	if err != nil {
		t.Fatal(err)
	}
	if len(snapshot.Devices) != 4 || len(snapshot.OrphanedDevices) != 0 {
		t.Fatalf("four-device migration did not preserve cardinality: %#v", snapshot)
	}
	restored := RestorePersistenceMock(snapshot, *registry)
	if restored["device-delta"].Status != "disabled" {
		t.Fatalf("disabled registry authority did not win: %#v", restored["device-delta"])
	}
	for deviceID, state := range restored {
		if state.Status == "online" || !state.Stale {
			t.Fatalf("restored %s became online/fresh: %#v", deviceID, state)
		}
	}
}
