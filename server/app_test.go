package main

import (
	"bytes"
	"net"
	"os"
	"reflect"
	"testing"

	"github.com/cppla/serverstatus/server/contracts"
)

func TestTrafficBaselinesResetIndependently(t *testing.T) {
	node := &NodeState{LastNetworkIn: 100, LastNetworkOut: 0}
	updateTrafficBaselines(node, 150, 500, false)
	if node.LastNetworkIn != 100 || node.LastNetworkOut != 500 {
		t.Fatalf("missing outbound baseline was not initialized independently: %#v", node)
	}

	node.LastNetworkOut = 700
	updateTrafficBaselines(node, 200, 50, false)
	if node.LastNetworkIn != 100 || node.LastNetworkOut != 50 {
		t.Fatalf("outbound counter reset changed the wrong baseline: %#v", node)
	}

	updateTrafficBaselines(node, 900, 800, true)
	if node.LastNetworkIn != 900 || node.LastNetworkOut != 800 {
		t.Fatalf("monthly reset did not reset both baselines: %#v", node)
	}
}

func TestDisconnectPreservesOfflineDisplayMetadata(t *testing.T) {
	app := newTestApp(t, minimalTestConfig())
	client, server := net.Pipe()
	defer client.Close()
	defer server.Close()

	app.nodeMu.Lock()
	node := app.nodes["s01"]
	node.Connected = true
	node.Connection = server
	node.ConnectionID = 42
	node.HasUpdate = true
	node.Stats = AgentStats{OS: "linux", CPUModel: "Test CPU"}
	app.nodeMu.Unlock()

	app.disconnectAgent("s01", server, 42)
	serverStats := app.SnapshotStats()["servers"].([]any)[0].(map[string]any)
	if serverStats["online4"] != false || serverStats["online6"] != false {
		t.Fatalf("disconnected node remained online: %#v", serverStats)
	}
	if serverStats["os"] != "linux" || serverStats["cpu_model"] != "Test CPU" {
		t.Fatalf("offline display metadata was discarded: %#v", serverStats)
	}
}

func TestInvalidMonitorUpdateRetainsLastKnownGoodConfig(t *testing.T) {
	app := newTestApp(t, minimalTestConfig())
	beforeDocument := app.ConfigSnapshot()
	beforeRuntime := app.RuntimeSnapshot()
	beforeGeneration := app.generation.Load()
	beforeFile, err := os.ReadFile(app.opts.ConfigPath)
	if err != nil {
		t.Fatal(err)
	}
	invalid := app.ConfigSnapshot()
	invalid["monitors"] = []any{map[string]any{
		"name":     "unsafe",
		"host":     "https://example.invalid/?password=must-not-leak",
		"type":     "https",
		"interval": 60,
	}}
	if _, apiErr := app.ReplaceConfig(invalid); apiErr == nil ||
		apiErr.Status != 400 ||
		apiErr.Message != "monitor configuration is invalid" {
		t.Fatalf("invalid monitor update was not rejected safely: %#v", apiErr)
	}
	afterFile, err := os.ReadFile(app.opts.ConfigPath)
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(app.ConfigSnapshot(), beforeDocument) ||
		!reflect.DeepEqual(app.RuntimeSnapshot(), beforeRuntime) ||
		app.generation.Load() != beforeGeneration ||
		!bytes.Equal(beforeFile, afterFile) {
		t.Fatal("invalid monitor update replaced last-known-good configuration")
	}
}

func TestVirtualStatsProjectionNeverFabricatesExecutionHostTelemetry(t *testing.T) {
	device := testRegistryDevice("site-68", "Site 68", 10, true, "device_v2", nil)
	device.ClientType = "virtual"
	device.ExecutionLocation = "rs820-preview"
	device.AllowedCollectors = []string{"unifi"}
	device.ConfiguredCollectors = []string{"unifi"}
	device.AllowedSources = map[string][]string{"unifi": {"remote_ssh"}}
	device.AllowedTargets = map[string][]string{"unifi": {"udw-site-68"}}
	registry := testRegistry(device)
	app := newMultiDeviceTestApp(t, minimalTestConfig(), registry, contracts.LegacyMappingDocument{
		Version:  1,
		Mappings: []contracts.LegacyDeviceMapping{{Username: "s01", DeviceID: "site-68"}},
	})

	projected := app.SnapshotStats()["servers"].([]any)[0].(map[string]any)
	for _, forbidden := range []string{
		"host", "online4", "online6", "cpu", "cpu_model", "cpu_cores", "os",
		"uptime", "uptime_seconds", "load_1", "memory_total", "memory_used",
		"hdd_total", "hdd_used", "network_rx", "network_tx", "network_in", "network_out",
		"last_network_in", "last_network_out", "io_read", "io_write",
	} {
		if _, exists := projected[forbidden]; exists {
			t.Fatalf("Virtual stats projection fabricated host field %q: %#v", forbidden, projected[forbidden])
		}
	}
	if projected["client_type"] != "virtual" || projected["execution_location"] != "rs820-preview" || projected["display_name"] != "Site 68" {
		t.Fatalf("Virtual Registry identity was not projected: %#v", projected)
	}
	diagnostics, ok := projected["collection_diagnostics"].([]CollectionDiagnostic)
	if !ok {
		t.Fatalf("Virtual collection diagnostics have unexpected type: %T", projected["collection_diagnostics"])
	}
	for _, diagnostic := range diagnostics {
		if diagnostic.Domain != "unifi" {
			t.Fatalf("unconfigured collector diagnostic leaked into Virtual projection: %#v", diagnostic)
		}
	}
}
