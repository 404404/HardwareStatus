package main

import (
	"encoding/json"
	"net/http"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/cppla/serverstatus/server/contracts"
)

func previewBool(value bool) *bool { return &value }

func previewUniFi(stamp string, wans []UniFiAPIWAN) UniFiStats {
	stats := NewNotReportedUniFiStats()
	stats.Configured = true
	stats.Profile = stringPointer("unknown")
	stats.Transport.Status = UniFiTransportAvailable
	stats.UpdatedAt = &stamp
	stats.Transport.LastAttempt, stats.Transport.LastSuccess = &stamp, &stamp
	stats.API = &UniFiAPIStats{
		Enabled: true, Status: "available", LastAttempt: &stamp, LastSuccess: &stamp,
		Endpoints: []UniFiAPIEndpoint{},
		Telemetry: &UniFiAPITelemetry{
			Identity: &UniFiAPIIdentity{Status: stringPointer("online")}, WANs: wans,
			Uplinks: []UniFiAPIUplink{}, Temperatures: []UniFiAPITemperature{},
			Ports: []UniFiAPIPort{}, LAGs: []UniFiAPILAG{},
		},
	}
	return stats
}

func previewEasyTier(stamp string) EasyTierStats {
	stats := validEasyTierFixture()
	stats.Source = EasyTierSourceReporter
	stats.UpdatedAt = &stamp
	stats.Node.InstanceName = stringPointer("Preview mesh")
	stats.Node.OverlayIPv4 = stringPointer("10.254.0.12")
	return stats
}

func TestTopologyPreviewFixtures(t *testing.T) {
	stamp := "2026-08-10T12:00:00Z"
	unifi := previewUniFi(stamp, []UniFiAPIWAN{{Name: stringPointer("WAN 1"), ISP: stringPointer("Example carrier"), Online: previewBool(true)}})
	raw, err := json.Marshal(unifi)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := DecodeUniFiStatsJSON(raw); err != nil {
		t.Fatalf("invalid preview UniFi fixture: %v", err)
	}
	mesh := previewEasyTier(stamp)
	raw, err = json.Marshal(mesh)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := DecodeEasyTierStatsJSON(raw); err != nil {
		t.Fatalf("invalid preview EasyTier fixture: %v", err)
	}
}

// This test binary is the isolated preview harness. It never starts collectors,
// the agent listener, persistence workers, or production network probes.
func TestTopologyPreviewServer(t *testing.T) {
	if os.Getenv("HARDWARESTATUS_TOPOLOGY_PREVIEW") != "1" {
		t.Skip("isolated preview only")
	}
	host := testRegistryDevice("host-a", "Preview full client", 1, true, "device_v2", nil)
	remote := testRegistryDevice("remote", "Preview collection client", 2, true, "device_v2", nil)
	remote.ClientType, remote.ExecutionLocation = "virtual", "preview-host"
	remote.AllowedCollectors = []string{"unifi", "easytier"}
	remote.ConfiguredCollectors = []string{"unifi", "easytier"}
	remote.AllowedSources = map[string][]string{"unifi": {"remote_api"}, "easytier": {"push"}}
	remote.AllowedTargets = map[string][]string{"unifi": {"gateway-a"}, "easytier": {"mesh-a"}}
	doc := ConfigDocument{"servers": []any{}, "monitors": []any{}, "sslcerts": []any{}}
	dataDir := os.Getenv("HARDWARESTATUS_PREVIEW_DATA")
	if dataDir == "" {
		t.Fatal("preview data directory is required")
	}
	configPath := filepath.Join(dataDir, "config.json")
	registryPath := filepath.Join(dataDir, "registry.json")
	mappingPath := filepath.Join(dataDir, "mapping.json")
	writeJSONTestFile(t, configPath, doc)
	writeJSONTestFile(t, registryPath, testRegistry(host, remote))
	writeJSONTestFile(t, mappingPath, contracts.LegacyMappingDocument{Version: 1})
	app, err := NewApp(Options{ConfigPath: configPath, RegistryPath: registryPath, LegacyMappingPath: mappingPath,
		StatsPath: filepath.Join(dataDir, "stats.json"), PersistencePath: filepath.Join(dataDir, "state-v2.json"),
		TokensStatePath: filepath.Join(dataDir, "tokens.json"), AdminToken: "test-token"})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(app.Close)
	app.opts.WebDir = os.Getenv("HARDWARESTATUS_PREVIEW_WEB")
	if app.opts.WebDir == "" {
		t.Fatal("preview web directory is required")
	}
	var topology Topology
	if err := json.Unmarshal([]byte(topologyTestDocument), &topology); err != nil {
		t.Fatal(err)
	}
	for i := range topology.Nodes {
		if topology.Nodes[i].ID == "gateway" {
			topology.Nodes[i].Bindings = []TopologyBinding{{DeviceID: "remote"}}
		}
	}
	topology.Nodes = append(topology.Nodes,
		TopologyNode{ID: "site-b", Type: "site", DisplayName: "Preview site B", Parent: "internet", Subnets: []string{"198.51.100.0/24"}, Order: 10},
		TopologyNode{ID: "gateway-b", Type: "gateway", DisplayName: "Preview gateway B", Parent: "site-b", Collector: "unifi", TargetID: "gateway-b", Bindings: []TopologyBinding{{DeviceID: "host-a"}}, Order: 11},
		TopologyNode{ID: "keystone", Type: "service", DisplayName: "Preview Keystone", Parent: "host", Collector: "keystone", TargetID: "preview-keystone", Order: 12})
	raw, err := json.Marshal(topology)
	if err != nil {
		t.Fatal(err)
	}
	app.topology, err = DecodeTopology(raw, app.registry)
	if err != nil {
		t.Fatal(err)
	}
	// A separate local export exercises the optional adapter without contacting Keystone.
	app.opts.KeystoneStatusPath = filepath.Join(t.TempDir(), "keystone.json")
	seed := func() {
		now := time.Now().UTC()
		stamp := now.Format(time.RFC3339)
		app.nodeMu.Lock()
		for _, node := range app.nodes {
			node.HasUpdate, node.LastSeen, node.LastUpdate, node.CollectedAt = true, now, now, now
			node.ProtocolMode, node.IdentityStatus, node.Restored = "device_v2", "unknown", false
		}
		physical := app.nodes["host-a"]
		physical.Stats = AgentStats{CPU: 23, MemoryTotal: 16000000000, MemoryUsed: 7500000000,
			HDDTotal: 1000000000000, HDDUsed: 370000000000, NetworkRatesObserved: true,
			NetworkRX: 18000000, NetworkTX: 2200000}
		virtual := app.nodes["remote"]
		virtual.CollectionContext = &contracts.CollectionContext{ClientType: "virtual", ExecutionLocation: "preview-host",
			Collectors: map[string]contracts.CollectionSourceContext{
				"unifi":    {TargetID: "gateway-a", Sources: []string{"remote_api"}},
				"easytier": {TargetID: "mesh-a", Sources: []string{"push"}},
			}}
		unifi := previewUniFi(stamp, []UniFiAPIWAN{
			{Name: stringPointer("WAN 1"), ISP: stringPointer("Example carrier"), Role: stringPointer("active"), LinkState: stringPointer("up"), Online: previewBool(true)},
			{Name: stringPointer("WAN 2"), Role: stringPointer("backup"), LinkState: stringPointer("up"), Online: previewBool(false)},
		})
		virtual.Extension.UniFi = &unifi
		localUniFi := previewUniFi(stamp, []UniFiAPIWAN{{Name: stringPointer("WAN"), ISP: stringPointer("Example secondary carrier"), LinkState: stringPointer("up"), Online: previewBool(true)}})
		physical.Extension.UniFi = &localUniFi
		mesh := previewEasyTier(stamp)
		virtual.Extension.EasyTier = &mesh
		app.nodeMu.Unlock()
		data, _ := json.Marshal(map[string]any{"version": 1, "targets": []any{map[string]any{
			"target_id": "preview-keystone", "observed_at": stamp, "state": "running", "cameras": map[string]int{"online": 2, "total": 3},
		}}})
		if err := os.WriteFile(app.opts.KeystoneStatusPath, data, 0600); err != nil {
			t.Errorf("write preview export: %v", err)
		}
	}
	seed()
	if err := app.PersistStats(); err != nil {
		t.Fatal(err)
	}
	go func() {
		for range time.Tick(10 * time.Second) {
			seed()
		}
	}()
	listen := os.Getenv("HARDWARESTATUS_PREVIEW_LISTEN")
	if listen == "" {
		listen = "0.0.0.0:8080"
	}
	t.Fatal(http.ListenAndServe(listen, app.router()))
}
