package main

import (
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"net"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/cppla/serverstatus/server/contracts"
)

func TestMultiDeviceRuntimeLoadsAtomicallyAndRekeysNodes(t *testing.T) {
	registry := testRegistry(
		testRegistryDevice("device-beta", "Beta", 10, true, "device_v2", nil),
		testRegistryDevice("device-alpha", "Alpha", 20, true, "legacy", nil),
		testRegistryDevice("device-gamma", "Gamma", 25, true, "device_v2", nil),
		testRegistryDevice("device-delta", "Delta", 30, false, "device_v2", nil),
	)
	registry.Defaults.DefaultDeviceID = "device-alpha"
	app := newMultiDeviceTestApp(t, minimalTestConfig(), registry, contracts.LegacyMappingDocument{
		Version: 1,
		Mappings: []contracts.LegacyDeviceMapping{{
			Username: "s01", DeviceID: "device-alpha",
		}},
	})
	if !app.multiDeviceEnabled() {
		t.Fatal("valid registry and mapping did not enable multi-device runtime")
	}
	if app.nodes["s01"] != nil || app.nodes["device-alpha"] == nil ||
		app.nodes["device-beta"] == nil || app.nodes["device-gamma"] == nil ||
		app.nodes["device-delta"] == nil {
		t.Fatalf("nodes were not exclusively re-keyed by device_id: %#v", app.nodes)
	}

	stats := app.SnapshotStats()
	servers := stats["servers"].([]any)
	if len(servers) != 4 {
		t.Fatalf("registered devices were not completely projected: %#v", servers)
	}
	wantIDs := []string{"device-beta", "device-alpha", "device-gamma", "device-delta"}
	wantStatuses := []string{"never_seen", "never_seen", "never_seen", "disabled"}
	for index, item := range servers {
		server := item.(map[string]any)
		if server["device_id"] != wantIDs[index] || server["status"] != wantStatuses[index] {
			t.Fatalf("unexpected stable projection at %d: %#v", index, server)
		}
		if server["status"] == "disabled" &&
			(server["identity_status"] != "disabled" || server["protocol_mode"] != "none") {
			t.Fatalf("disabled registry authority did not win: %#v", server)
		}
		if server["expected_fqdn"] != nil || server["reported_fqdn"] != nil {
			t.Fatalf("browser projection exposed FQDN evidence: %#v", server)
		}
	}
	if stats["default_device_id"] != "device-alpha" || stats["schema_version"] != 2 {
		t.Fatalf("missing multi-device document metadata: %#v", stats)
	}
	encoded, err := json.Marshal(stats)
	if err != nil {
		t.Fatal(err)
	}
	for _, forbidden := range []string{
		`"mappings"`, `"ownership"`, `"orphaned_devices"`,
		`"password"`, `"username"`, "alpha.example.invalid",
	} {
		if strings.Contains(string(encoded), forbidden) {
			t.Fatalf("browser stats leaked internal field %q", forbidden)
		}
	}
	if _, err := app.ingestDeviceUpdate(
		"device-delta", "device_v2", time.Now(), []byte(`{"cpu":99}`), 1,
	); !errors.Is(err, errDeviceDisabled) {
		t.Fatalf("disabled registry device accepted an update: %v", err)
	}
	before := len(app.nodes)
	if _, err := app.ingestDeviceUpdate(
		"unknown-device", "device_v2", time.Now(), []byte(`{"cpu":99}`), 1,
	); !errors.Is(err, errDeviceNotRegistered) || len(app.nodes) != before {
		t.Fatalf("unknown device was accepted or auto-created: %v", err)
	}
}

func TestStageEStatsProjectionPublishesSixteenStableDevices(t *testing.T) {
	devices := make([]contracts.RegistryDevice, 0, contracts.MaxRegisteredDevices)
	for index := contracts.MaxRegisteredDevices - 1; index >= 0; index-- {
		deviceID := fmt.Sprintf("device-%02d", index)
		devices = append(devices, testRegistryDevice(
			deviceID, fmt.Sprintf("Device %02d", index), index,
			true, "device_v2", nil,
		))
	}
	registry := testRegistry(devices...)
	registry.Defaults.DefaultDeviceID = "device-00"
	app := newMultiDeviceTestApp(
		t, minimalTestConfig(), registry,
		contracts.LegacyMappingDocument{Version: 1},
	)
	stats := app.SnapshotStats()
	if stats["schema_version"] != 2 ||
		stats["default_device_id"] != "device-00" {
		t.Fatalf("Stage E stats metadata is incomplete: %#v", stats)
	}
	servers := stats["servers"].([]any)
	if len(servers) != contracts.MaxRegisteredDevices {
		t.Fatalf("Stage E stats truncated devices: %d", len(servers))
	}
	for index, raw := range servers {
		server := raw.(map[string]any)
		wantID := fmt.Sprintf("device-%02d", index)
		if server["device_id"] != wantID ||
			server["display_name"] != fmt.Sprintf("Device %02d", index) ||
			server["status"] != "never_seen" ||
			server["identity_status"] != "unknown" ||
			server["protocol_mode"] != "none" ||
			server["expected_fqdn"] != nil ||
			server["reported_fqdn"] != nil {
			t.Fatalf("unexpected Stage E projection at %d: %#v", index, server)
		}
	}
}

func TestStageERegistryDisplayNameRemainsAuthoritative(t *testing.T) {
	registry := testRegistry(
		testRegistryDevice("device-alpha", "Registry Alpha", 10, true, "device_v2", nil),
	)
	app := newMultiDeviceTestApp(
		t, minimalTestConfig(), registry,
		contracts.LegacyMappingDocument{Version: 1},
	)
	now := time.Now().UTC()
	reportedName := "Reported Host"
	reportedHostname := "reported-host"
	reportedFQDN := "reported-host.example.invalid"
	if _, err := app.ingestDeviceUpdateAt(deviceIngestRequest{
		DeviceID: "device-alpha", ProtocolMode: "device_v2",
		CollectedAt: now, FlatStats: []byte(`{"cpu":17}`), Generation: 1,
		ReportedName: &reportedName, ReportedHostname: &reportedHostname,
		ReportedFQDN: &reportedFQDN,
	}, now); err != nil {
		t.Fatalf("valid update was rejected: %v", err)
	}

	server := app.SnapshotStats()["servers"].([]any)[0].(map[string]any)
	if server["display_name"] != "Registry Alpha" || server["name"] != "Registry Alpha" {
		t.Fatalf("reported identity overrode registry display name: %#v", server)
	}
	if server["expected_fqdn"] != nil || server["reported_fqdn"] != nil {
		t.Fatalf("browser projection exposed identity evidence: %#v", server)
	}

	renamedRegistry := testRegistry(
		testRegistryDevice("device-alpha", "Registry Alpha Renamed", 10, true, "device_v2", nil),
	)
	app.registry = &renamedRegistry
	app.applyValidatedConfig(app.ConfigSnapshot(), app.RuntimeSnapshot(), false)
	renamed := app.SnapshotStats()["servers"].([]any)[0].(map[string]any)
	if renamed["display_name"] != "Registry Alpha Renamed" ||
		renamed["name"] != "Registry Alpha Renamed" {
		t.Fatalf("registry rename did not update browser authority: %#v", renamed)
	}
	if _, exists := app.nodes["reported-host"]; exists {
		t.Fatal("reported hostname was promoted into a registered device")
	}
}

func TestInvalidMultiDeviceDocumentsFailStartupWithoutStateWrites(t *testing.T) {
	validRegistry := testRegistry(
		testRegistryDevice("device-alpha", "Alpha", 10, true, "legacy", nil),
	)
	cases := []struct {
		name        string
		registry    any
		mapping     any
		omitMapping bool
	}{
		{
			name: "unknown-registry-field",
			registry: map[string]any{
				"version": 1, "defaults": validRegistry.Defaults,
				"devices": validRegistry.Devices, "unexpected": true,
			},
			mapping: contracts.LegacyMappingDocument{Version: 1},
		},
		{
			name:     "missing-target",
			registry: validRegistry,
			mapping: contracts.LegacyMappingDocument{
				Version: 1,
				Mappings: []contracts.LegacyDeviceMapping{{
					Username: "s01", DeviceID: "missing-device",
				}},
			},
		},
		{
			name:     "missing-mapping-document",
			registry: validRegistry, omitMapping: true,
		},
		{
			name:     "mapping-username-not-in-runtime-config",
			registry: validRegistry,
			mapping: contracts.LegacyMappingDocument{
				Version: 1,
				Mappings: []contracts.LegacyDeviceMapping{{
					Username: "not-configured", DeviceID: "device-alpha",
				}},
			},
		},
	}
	for _, testCase := range cases {
		t.Run(testCase.name, func(t *testing.T) {
			directory := t.TempDir()
			configPath := filepath.Join(directory, "config.json")
			statsPath := filepath.Join(directory, "stats.json")
			persistencePath := filepath.Join(directory, "state-v2.json")
			registryPath := filepath.Join(directory, "registry.json")
			mappingPath := filepath.Join(directory, "legacy-mapping.json")
			writeJSONTestFile(t, configPath, minimalTestConfig())
			writeJSONTestFile(t, registryPath, testCase.registry)
			if !testCase.omitMapping {
				writeJSONTestFile(t, mappingPath, testCase.mapping)
			}
			app, err := NewApp(Options{
				ConfigPath: configPath, StatsPath: statsPath,
				PersistencePath: persistencePath, RegistryPath: registryPath,
				LegacyMappingPath: mappingPath, WebDir: directory,
				HTTPAddr: "127.0.0.1:0", AgentAddr: "127.0.0.1:0",
				AdminToken: "test-token",
			})
			if err == nil || app != nil {
				if app != nil {
					app.Close()
				}
				t.Fatalf(
					"invalid multi-device documents did not fail startup: app=%#v err=%v",
					app,
					err,
				)
			}
			for _, output := range []string{statsPath, persistencePath, persistencePath + "~"} {
				if _, statErr := os.Lstat(output); !errors.Is(statErr, os.ErrNotExist) {
					t.Fatalf("failed startup wrote runtime state %q: %v", filepath.Base(output), statErr)
				}
			}
		})
	}
}

func TestUnifiedIngestionOwnershipIdentityGenerationAndFreshness(t *testing.T) {
	expected := "alpha.example.invalid"
	registry := testRegistry(
		testRegistryDevice("device-alpha", "Alpha", 10, true, "device_v2", &expected),
		testRegistryDevice("device-beta", "Beta", 20, true, "device_v2", nil),
	)
	app := newMultiDeviceTestApp(
		t, minimalTestConfig(), registry, contracts.LegacyMappingDocument{Version: 1},
	)
	now := time.Date(2026, 7, 29, 4, 0, 0, 0, time.UTC)
	reported := expected
	issues, err := app.ingestDeviceUpdateAt(deviceIngestRequest{
		DeviceID: "device-alpha", ProtocolMode: "device_v2",
		CollectedAt: now.Add(-time.Minute), FlatStats: []byte(`{"cpu":11}`),
		Generation: 1, ReportedFQDN: &reported,
	}, now)
	if err != nil || len(issues) != 0 {
		t.Fatalf("valid v2 update was rejected: issues=%#v err=%v", issues, err)
	}
	if status := app.deviceStatusAt(app.nodes["device-alpha"], now); status != "online" {
		t.Fatalf("accepted device is not online: %s", status)
	}
	beforeRejected := *app.nodes["device-alpha"]
	beforeExtension, _ := json.Marshal(beforeRejected.Extension)

	if _, err := app.ingestDeviceUpdateAt(deviceIngestRequest{
		DeviceID: "device-alpha", ProtocolMode: "legacy_single_device",
		CollectedAt: now, FlatStats: []byte(`{"cpu":99}`), Generation: 2,
	}, now); !errors.Is(err, errInactiveOwner) {
		t.Fatalf("inactive owner was not rejected: %v", err)
	}
	if app.nodes["device-alpha"].Stats.CPU != 11 {
		t.Fatal("inactive owner overwrote accepted data")
	}
	afterRejected := app.nodes["device-alpha"]
	afterExtension, _ := json.Marshal(afterRejected.Extension)
	if afterRejected.LastAcceptedGeneration != beforeRejected.LastAcceptedGeneration ||
		!afterRejected.LastSeen.Equal(beforeRejected.LastSeen) ||
		!afterRejected.CollectedAt.Equal(beforeRejected.CollectedAt) ||
		string(afterExtension) != string(beforeExtension) {
		t.Fatal("inactive owner modified generation, timestamps, or domain state")
	}

	mismatch := "other.example.invalid"
	if _, err := app.ingestDeviceUpdateAt(deviceIngestRequest{
		DeviceID: "device-alpha", ProtocolMode: "device_v2",
		CollectedAt: now, FlatStats: []byte(`{"cpu":99}`), Generation: 2,
		ReportedFQDN: &mismatch,
	}, now); !errors.Is(err, errDeviceIdentity) {
		t.Fatalf("identity mismatch was not rejected: %v", err)
	}
	if app.nodes["device-alpha"].Stats.CPU != 11 ||
		app.nodes["device-alpha"].IdentityError != beforeRejected.IdentityError ||
		app.nodes["device-alpha"].IdentityStatus != beforeRejected.IdentityStatus ||
		app.deviceStatusAt(app.nodes["device-alpha"], now) != "online" {
		t.Fatal("identity failure modified public device state")
	}
	if app.deviceIsStaleAt(app.nodes["device-alpha"], now) {
		t.Fatal("identity failure incorrectly changed server-time freshness")
	}

	if _, err := app.ingestDeviceUpdateAt(deviceIngestRequest{
		DeviceID: "device-alpha", ProtocolMode: "device_v2",
		CollectedAt: now, FlatStats: []byte(`{"cpu":22}`), Generation: 1,
		ReportedFQDN: &reported,
	}, now); !errors.Is(err, errStaleGeneration) {
		t.Fatalf("older generation was not rejected: %v", err)
	}
	if _, err := app.ingestDeviceUpdateAt(deviceIngestRequest{
		DeviceID: "device-alpha", ProtocolMode: "device_v2",
		CollectedAt: now.Add(MaxDeviceClockSkew + time.Second),
		FlatStats:   []byte(`{"cpu":22}`), Generation: 2, ReportedFQDN: &reported,
	}, now); !errors.Is(err, errDeviceClockSkew) {
		t.Fatalf("clock-skew bound was not enforced: %v", err)
	}

	node := app.nodes["device-alpha"]
	node.LastSeen = now.Add(-31 * time.Second)
	if status := app.deviceStatusAt(node, now); status != "stale" {
		t.Fatalf("stale threshold was not server-time based: %s", status)
	}
	node.LastSeen = now.Add(-61 * time.Second)
	if status := app.deviceStatusAt(node, now); status != "offline" {
		t.Fatalf("offline threshold was not server-time based: %s", status)
	}
}

func TestMultiDeviceConcurrentUpdatesRemainIsolatedAndNewestWins(t *testing.T) {
	registry := testRegistry(
		testRegistryDevice("device-alpha", "Alpha", 10, true, "device_v2", nil),
		testRegistryDevice("device-beta", "Beta", 20, true, "device_v2", nil),
	)
	app := newMultiDeviceTestApp(
		t, minimalTestConfig(), registry, contracts.LegacyMappingDocument{Version: 1},
	)
	now := time.Now().UTC()
	var wait sync.WaitGroup
	for _, deviceID := range []string{"device-alpha", "device-beta"} {
		deviceID := deviceID
		for generation := uint64(1); generation <= 64; generation++ {
			generation := generation
			wait.Add(1)
			go func() {
				defer wait.Done()
				_, _ = app.ingestDeviceUpdateAt(deviceIngestRequest{
					DeviceID: deviceID, ProtocolMode: "device_v2",
					CollectedAt: now.Add(time.Duration(generation) * time.Nanosecond),
					FlatStats:   []byte(fmt.Sprintf(`{"cpu":%d}`, generation)),
					Generation:  generation,
				}, now)
			}()
		}
	}
	wait.Wait()
	for _, deviceID := range []string{"device-alpha", "device-beta"} {
		node := app.nodes[deviceID]
		if node.LastAcceptedGeneration != 64 || node.Stats.CPU != 64 {
			t.Fatalf("%s did not retain its newest isolated update: %#v", deviceID, node)
		}
	}
	if apiErr := app.ReloadConfig(); apiErr != nil {
		t.Fatal(apiErr)
	}
	for _, deviceID := range []string{"device-alpha", "device-beta"} {
		node := app.nodes[deviceID]
		if node.LastAcceptedGeneration != 64 || node.Stats.CPU != 64 {
			t.Fatalf("config merge crossed or erased %s: %#v", deviceID, node)
		}
	}
}

func TestSixteenDevicesMaintainIndependentReplayBoundaries(t *testing.T) {
	devices := make([]contracts.RegistryDevice, 0, contracts.MaxRegisteredDevices)
	for index := 0; index < contracts.MaxRegisteredDevices; index++ {
		devices = append(devices, testRegistryDevice(
			fmt.Sprintf("device-%02d", index),
			fmt.Sprintf("Device %02d", index),
			index, true, "device_v2", nil,
		))
	}
	app := newMultiDeviceTestApp(
		t, minimalTestConfig(), testRegistry(devices...),
		contracts.LegacyMappingDocument{Version: 1},
	)
	now := time.Now().UTC()
	for index, device := range devices {
		collectedAt := now.Add(-time.Duration(index) * time.Second)
		digest := sha256.Sum256([]byte(device.ID))
		if _, err := app.ingestDeviceUpdateAt(deviceIngestRequest{
			DeviceID: device.ID, ProtocolMode: "device_v2",
			CollectedAt:   collectedAt,
			FlatStats:     []byte(fmt.Sprintf(`{"cpu":%d}`, index+1)),
			Generation:    uint64(index + 1),
			RequestDigest: digest, HasRequestDigest: true,
		}, now); err != nil {
			t.Fatalf("%s initial boundary failed: %v", device.ID, err)
		}
		if _, err := app.ingestDeviceUpdateAt(deviceIngestRequest{
			DeviceID: device.ID, ProtocolMode: "device_v2",
			CollectedAt:      collectedAt.Add(-time.Second),
			FlatStats:        []byte(`{"cpu":99}`),
			Generation:       uint64(100 + index),
			RequestDigest:    sha256.Sum256([]byte("stale-" + device.ID)),
			HasRequestDigest: true,
		}, now); !errors.Is(err, errStaleReport) {
			t.Fatalf("%s stale boundary was not isolated: %v", device.ID, err)
		}
		if app.nodes[device.ID].Stats.CPU != float64(index+1) {
			t.Fatalf("%s state crossed replay boundary: %#v", device.ID, app.nodes[device.ID])
		}
	}
}

func TestPartialDomainFailureProducesDegradedWithoutDroppingNativeStats(t *testing.T) {
	registry := testRegistry(
		testRegistryDevice("device-alpha", "Alpha", 10, true, "device_v2", nil),
	)
	app := newMultiDeviceTestApp(
		t, minimalTestConfig(), registry, contracts.LegacyMappingDocument{Version: 1},
	)
	payload := structuredUpdatePayload(t, "update-normal.json", map[string]any{"cpu": 41})
	var fields map[string]json.RawMessage
	_ = json.Unmarshal(payload, &fields)
	var hardware map[string]any
	_ = json.Unmarshal(fields["hardware"], &hardware)
	hardware["unexpected"] = true
	fields["hardware"] = mustRawJSON(t, hardware)
	payload, _ = json.Marshal(fields)
	now := time.Now()
	issues, err := app.ingestDeviceUpdateAt(deviceIngestRequest{
		DeviceID: "device-alpha", ProtocolMode: "device_v2",
		CollectedAt: now, FlatStats: payload, Generation: 1,
	}, now)
	if err != nil || len(issues) != 1 || app.nodes["device-alpha"].Stats.CPU != 41 {
		t.Fatalf("partial domain isolation failed: issues=%#v err=%v", issues, err)
	}
	if status := app.deviceStatusAt(app.nodes["device-alpha"], now); status != "degraded" {
		t.Fatalf("partial domain failure did not produce degraded: %s", status)
	}
}

func TestLegacyTCPAuthenticationMapsExplicitlyAndKeepsDuplicateRule(t *testing.T) {
	registry := testRegistry(
		testRegistryDevice("device-alpha", "Alpha", 10, true, "legacy", nil),
	)
	app := newMultiDeviceTestApp(t, minimalTestConfig(), registry, contracts.LegacyMappingDocument{
		Version: 1,
		Mappings: []contracts.LegacyDeviceMapping{{
			Username: "s01", DeviceID: "device-alpha",
		}},
	})
	server, client := net.Pipe()
	defer server.Close()
	defer client.Close()
	deviceID, connectionID, _, apiErr := app.connectAgent("s01", "secret", server, 4)
	if apiErr != nil || deviceID != "device-alpha" || connectionID == 0 {
		t.Fatalf("explicit legacy mapping failed: device=%q id=%d err=%v",
			deviceID, connectionID, apiErr)
	}
	now := time.Now()
	if _, err := app.ingestDeviceUpdateAt(deviceIngestRequest{
		DeviceID: deviceID, ProtocolMode: "legacy_single_device",
		CollectedAt: now, FlatStats: []byte(`{"cpu":17}`),
		Generation: 1, ConnectionID: connectionID,
	}, now); err != nil {
		t.Fatalf("legacy owner rejected legacy ingestion: %v", err)
	}
	if _, err := app.ingestDeviceUpdateAt(deviceIngestRequest{
		DeviceID: deviceID, ProtocolMode: "device_v2",
		CollectedAt: now, FlatStats: []byte(`{"cpu":99}`), Generation: 2,
	}, now); !errors.Is(err, errInactiveOwner) {
		t.Fatalf("legacy owner accepted device_v2 ingestion: %v", err)
	}
	otherServer, otherClient := net.Pipe()
	defer otherServer.Close()
	defer otherClient.Close()
	if _, _, _, apiErr := app.connectAgent("s01", "secret", otherServer, 4); apiErr == nil ||
		apiErr.Status != 409 {
		t.Fatalf("duplicate connection rule was not preserved: %v", apiErr)
	}
	app.disconnectAgent(deviceID, server, connectionID)
	if _, err := app.ingestDeviceUpdateAt(deviceIngestRequest{
		DeviceID: deviceID, ProtocolMode: "legacy_single_device",
		CollectedAt: now, FlatStats: []byte(`{"cpu":18}`),
		Generation: 2, ConnectionID: connectionID,
	}, now); !errors.Is(err, errInactiveConnection) {
		t.Fatalf("inactive connection generation updated state: %v", err)
	}

	unmapped := newMultiDeviceTestApp(
		t, minimalTestConfig(), registry, contracts.LegacyMappingDocument{Version: 1},
	)
	if _, _, _, apiErr := unmapped.connectAgent("s01", "secret", otherServer, 4); apiErr == nil ||
		apiErr.Status != 403 {
		t.Fatalf("username was implicitly promoted to device_id: %v", apiErr)
	}
}

func TestCutoverOwnershipAcceptsOnlyActiveProtocolAndExpiresFailClosed(t *testing.T) {
	future := time.Now().UTC().Add(24 * time.Hour).Format(time.RFC3339)
	for _, testCase := range []struct {
		name     string
		active   string
		mappings []contracts.LegacyDeviceMapping
		accept   string
		reject   string
	}{
		{
			name: "active-legacy", active: "legacy_single_device",
			mappings: []contracts.LegacyDeviceMapping{{
				Username: "s01", DeviceID: "device-alpha",
			}},
			accept: "legacy_single_device", reject: "device_v2",
		},
		{
			name: "active-v2", active: "device_v2",
			accept: "device_v2", reject: "legacy_single_device",
		},
	} {
		t.Run(testCase.name, func(t *testing.T) {
			enabled := true
			registry := testRegistry(contracts.RegistryDevice{
				ID: "device-alpha", DisplayName: "Alpha", Enabled: &enabled,
				Order: 10, Tags: []string{},
				Ingestion: contracts.IngestionOwnership{
					Mode: "cutover", ActiveProtocol: &testCase.active,
					CutoverNotAfter: &future,
				},
			})
			app := newMultiDeviceTestApp(t, minimalTestConfig(), registry, contracts.LegacyMappingDocument{
				Version: 1, Mappings: testCase.mappings,
			})
			now := time.Now()
			if _, err := app.ingestDeviceUpdateAt(deviceIngestRequest{
				DeviceID: "device-alpha", ProtocolMode: testCase.accept,
				CollectedAt: now, FlatStats: []byte(`{"cpu":10}`), Generation: 1,
			}, now); err != nil {
				t.Fatalf("active cutover protocol was rejected: %v", err)
			}
			if _, err := app.ingestDeviceUpdateAt(deviceIngestRequest{
				DeviceID: "device-alpha", ProtocolMode: testCase.reject,
				CollectedAt: now, FlatStats: []byte(`{"cpu":20}`), Generation: 2,
			}, now); !errors.Is(err, errInactiveOwner) {
				t.Fatalf("inactive cutover protocol was accepted: %v", err)
			}
		})
	}

	expired := time.Now().UTC().Add(-time.Minute).Format(time.RFC3339)
	active := "legacy_single_device"
	enabled := true
	expiredRegistry := testRegistry(contracts.RegistryDevice{
		ID: "device-alpha", DisplayName: "Alpha", Enabled: &enabled,
		Order: 10, Tags: []string{},
		Ingestion: contracts.IngestionOwnership{
			Mode: "cutover", ActiveProtocol: &active, CutoverNotAfter: &expired,
		},
	})
	directory := t.TempDir()
	configPath := filepath.Join(directory, "config.json")
	registryPath := filepath.Join(directory, "registry.json")
	mappingPath := filepath.Join(directory, "legacy-mapping.json")
	writeJSONTestFile(t, configPath, minimalTestConfig())
	writeJSONTestFile(t, registryPath, expiredRegistry)
	writeJSONTestFile(t, mappingPath, contracts.LegacyMappingDocument{
		Version: 1,
		Mappings: []contracts.LegacyDeviceMapping{{
			Username: "s01", DeviceID: "device-alpha",
		}},
	})
	app, err := NewApp(Options{
		ConfigPath:   configPath,
		StatsPath:    filepath.Join(directory, "stats.json"),
		RegistryPath: registryPath, LegacyMappingPath: mappingPath,
		WebDir: directory, HTTPAddr: "127.0.0.1:0", AgentAddr: "127.0.0.1:0",
	})
	if err == nil || app != nil {
		if app != nil {
			app.Close()
		}
		t.Fatalf("expired cutover did not fail startup: app=%#v err=%v", app, err)
	}
}

func newMultiDeviceTestApp(
	t *testing.T,
	doc ConfigDocument,
	registry contracts.DeviceRegistry,
	mapping contracts.LegacyMappingDocument,
) *App {
	t.Helper()
	return newMultiDeviceTestAppRaw(t, doc, registry, mapping, false)
}

func newMultiDeviceTestAppRaw(
	t *testing.T,
	doc ConfigDocument,
	registry any,
	mapping any,
	omitMapping bool,
) *App {
	t.Helper()
	directory := t.TempDir()
	configPath := filepath.Join(directory, "config.json")
	statsPath := filepath.Join(directory, "stats.json")
	persistencePath := filepath.Join(directory, "state-v2.json")
	registryPath := filepath.Join(directory, "registry.json")
	mappingPath := filepath.Join(directory, "legacy-mapping.json")
	writeJSONTestFile(t, configPath, doc)
	writeJSONTestFile(t, registryPath, registry)
	if !omitMapping {
		writeJSONTestFile(t, mappingPath, mapping)
	}
	app, err := NewApp(Options{
		ConfigPath: configPath, StatsPath: statsPath,
		PersistencePath: persistencePath, RegistryPath: registryPath,
		LegacyMappingPath: mappingPath, WebDir: directory,
		HTTPAddr: "127.0.0.1:0", AgentAddr: "127.0.0.1:0",
		AdminToken: "test-token",
	})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(app.Close)
	return app
}

func writeJSONTestFile(t *testing.T, path string, value any) {
	t.Helper()
	data, err := json.MarshalIndent(value, "", "  ")
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, data, 0o600); err != nil {
		t.Fatal(err)
	}
}

func testRegistry(devices ...contracts.RegistryDevice) contracts.DeviceRegistry {
	return contracts.DeviceRegistry{
		Version: 1,
		Defaults: contracts.RegistryDefaults{
			DefaultDeviceID: devices[0].ID,
			StaleSeconds:    30,
			OfflineSeconds:  60,
		},
		Devices: devices,
	}
}

func testRegistryDevice(
	id string,
	displayName string,
	order int,
	enabled bool,
	mode string,
	expectedFQDN *string,
) contracts.RegistryDevice {
	protocol := "device_v2"
	if mode == "legacy" {
		protocol = "legacy_single_device"
	}
	return contracts.RegistryDevice{
		ID: id, DisplayName: displayName, ExpectedFQDN: expectedFQDN,
		Enabled: &enabled, Order: order, Tags: []string{},
		Ingestion: contracts.IngestionOwnership{
			Mode: mode, ActiveProtocol: &protocol,
		},
	}
}

// Exercise the exact boundary with a fixed clock, independently of HTTP
// scheduling and RFC3339's second-resolution timestamps.
func TestDeviceCollectedAtExactClockSkewBoundary(t *testing.T) {
	now := time.Date(2026, 1, 1, 12, 0, 0, 0, time.UTC)
	for _, tc := range []struct {
		offset time.Duration
		valid  bool
	}{
		{-MaxDeviceClockSkew - time.Nanosecond, false},
		{-MaxDeviceClockSkew, true},
		{MaxDeviceClockSkew, true},
		{MaxDeviceClockSkew + time.Nanosecond, false},
	} {
		err := validateDeviceCollectedAt(now.Add(tc.offset), now)
		if (err == nil) != tc.valid {
			t.Errorf("offset %s: valid=%v, err=%v", tc.offset, tc.valid, err)
		}
	}
}
