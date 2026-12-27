package main

import (
	"crypto/rand"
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
	stats := validUniFiFixture("unknown")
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

// previewScenario uses only synthetic observations. The subnet relationships
// follow the review request and are never loaded as application defaults.
func previewScenario() (contracts.DeviceRegistry, Topology) {
	devices := []contracts.RegistryDevice{
		testRegistryDevice("host-a", "Preview client A", 1, true, "device_v2", nil),
		testRegistryDevice("host-b", "Preview client B", 2, true, "device_v2", nil),
		testRegistryDevice("host-c", "Preview client C", 3, true, "device_v2", nil),
		testRegistryDevice("host-stale", "Preview stale client", 4, true, "device_v2", nil),
		testRegistryDevice("host-offline", "Preview offline client", 5, true, "device_v2", nil),
		testRegistryDevice("host-disabled", "Preview disabled client", 6, false, "device_v2", nil),
		testRegistryDevice("host-unseen", "Preview unobserved client", 7, true, "device_v2", nil),
	}
	remote := testRegistryDevice("remote", "Preview collection client", 8, true, "device_v2", nil)
	remote.ClientType, remote.ExecutionLocation = "virtual", "preview-host"
	remote.AllowedCollectors = []string{"unifi", "easytier"}
	remote.ConfiguredCollectors = []string{"unifi", "easytier"}
	remote.AllowedSources = map[string][]string{"unifi": {"remote_api"}, "easytier": {"push"}}
	remote.AllowedTargets = map[string][]string{"unifi": {"gateway-a"}, "easytier": {"mesh-a"}}
	devices[0].ConfiguredCollectors = []string{"unifi", "easytier"}
	devices[1].ConfiguredCollectors = []string{"unifi", "easytier"}
	devices[2].ConfiguredCollectors = []string{"unifi", "lucky"}
	devices = append(devices, remote)
	registry := testRegistry(devices...)
	var topology Topology
	err := json.Unmarshal([]byte(`{"version":1,"nodes":[
      {"id":"internet","type":"internet","display_name":"Internet","order":0},
      {"id":"site-a","type":"site","display_name":"Preview site A","parent":"internet","subnets":["192.168.88.0/24","192.168.22.0/24"],"order":1},
      {"id":"gateway-a","type":"gateway","display_name":"UDM SE · Preview","parent":"site-a","collector":"unifi","target_id":"gateway-a","bindings":[{"device_id":"remote"},{"device_id":"host-a"}],"addresses":["192.168.88.1"],"order":2},
      {"id":"host-a","type":"device","display_name":"Preview client A","parent":"gateway-a","bindings":[{"device_id":"host-a"}],"addresses":["192.168.88.20","2001:db8::20"],"order":3},
      {"id":"mesh-a","type":"service","display_name":"Preview EasyTier A","parent":"gateway-a","collector":"easytier","target_id":"mesh-a","bindings":[{"device_id":"remote"},{"device_id":"host-a"}],"order":4},
      {"id":"keystone","type":"service","display_name":"Preview Keystone","parent":"host-a","collector":"keystone","target_id":"preview-keystone","order":5},
      {"id":"site-b","type":"site","display_name":"Preview site B","parent":"internet","subnets":["192.168.68.0/24","192.168.110.0/24"],"order":10},
      {"id":"gateway-b","type":"gateway","display_name":"UCG Max · Preview","parent":"site-b","collector":"unifi","target_id":"gateway-b","bindings":[{"device_id":"host-b"}],"addresses":["192.168.68.1"],"order":11},
      {"id":"host-b","type":"device","display_name":"Preview client B","parent":"gateway-b","bindings":[{"device_id":"host-b"}],"addresses":["192.168.68.20"],"order":12},
      {"id":"mesh-b","type":"service","display_name":"Preview EasyTier B","parent":"host-b","collector":"easytier","target_id":"mesh-b","bindings":[{"device_id":"host-b"}],"order":13},
      {"id":"site-c","type":"site","display_name":"Preview site C","parent":"internet","subnets":["192.168.8.0/24"],"order":20},
      {"id":"gateway-c","type":"gateway","display_name":"UDM · Preview","parent":"site-c","collector":"unifi","target_id":"gateway-c","bindings":[{"device_id":"host-c"}],"addresses":["192.168.8.1"],"order":21},
      {"id":"host-c","type":"device","display_name":"Preview client C","parent":"gateway-c","bindings":[{"device_id":"host-c"}],"addresses":["192.168.8.20"],"order":22},
      {"id":"hermes","type":"service","display_name":"Preview Hermes","parent":"host-c","collector":"hermes","target_id":"hermes-c","bindings":[{"device_id":"host-c"}],"order":23},
      {"id":"site-d","type":"site","display_name":"Preview site without UniFi","parent":"internet","subnets":["198.51.100.0/24"],"order":30},
      {"id":"lucky","type":"service","display_name":"Preview Lucky","parent":"site-d","collector":"lucky","target_id":"lucky-d","bindings":[{"device_id":"host-c"}],"order":31},
      {"id":"mesh-unobserved","type":"service","display_name":"Preview EasyTier unobserved","parent":"site-d","collector":"easytier","target_id":"mesh-unobserved","order":32}
    ]}`), &topology)
	if err != nil {
		panic(err)
	}
	return registry, topology
}

func TestTopologyPreviewScenario(t *testing.T) {
	registry, topology := previewScenario()
	if err := contracts.ValidateRegistry(&registry, time.Now()); err != nil {
		t.Fatal(err)
	}
	raw, err := json.Marshal(topology)
	if err != nil {
		t.Fatal(err)
	}
	if _, err = DecodeTopology(raw, &registry); err != nil {
		t.Fatal(err)
	}
	counts := map[string]int{}
	for _, node := range topology.Nodes {
		counts[node.Type]++
	}
	if counts["gateway"] != 3 || counts["device"] != 3 || counts["site"] != 4 {
		t.Fatalf("incomplete review scenario: %v", counts)
	}
}

// This test binary is the isolated preview harness. It never starts collectors,
// the agent listener, persistence workers, or production network probes.
func TestTopologyPreviewServer(t *testing.T) {
	if os.Getenv("HARDWARESTATUS_TOPOLOGY_PREVIEW") != "1" {
		t.Skip("isolated preview only")
	}
	registry, topology := previewScenario()
	doc := ConfigDocument{"servers": []any{}, "monitors": []any{}, "sslcerts": []any{}}
	dataDir := os.Getenv("HARDWARESTATUS_PREVIEW_DATA")
	if dataDir == "" {
		t.Fatal("preview data directory is required")
	}
	configPath := filepath.Join(dataDir, "config.json")
	registryPath := filepath.Join(dataDir, "registry.json")
	mappingPath := filepath.Join(dataDir, "mapping.json")
	writeJSONTestFile(t, configPath, doc)
	writeJSONTestFile(t, registryPath, registry)
	writeJSONTestFile(t, mappingPath, contracts.LegacyMappingDocument{Version: 1})
	test_token := rand.Text()
	app, err := NewApp(Options{ConfigPath: configPath, RegistryPath: registryPath, LegacyMappingPath: mappingPath,
		StatsPath: filepath.Join(dataDir, "stats.json"), PersistencePath: filepath.Join(dataDir, "state-v2.json"),
		TokensStatePath: filepath.Join(dataDir, "tokens.json"), AdminToken: test_token})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(app.Close)
	app.opts.WebDir = os.Getenv("HARDWARESTATUS_PREVIEW_WEB")
	if app.opts.WebDir == "" {
		t.Fatal("preview web directory is required")
	}
	raw, err := json.Marshal(topology)
	if err != nil {
		t.Fatal(err)
	}
	app.topology, err = DecodeTopology(raw, app.registry)
	if err != nil {
		t.Fatal(err)
	}
	app.opts.KeystoneStatusPath = filepath.Join(t.TempDir(), "keystone.json")
	// The preview never starts background workers. Enable only the cached
	// synthetic Tokens view so navigation can be reviewed without an upstream.
	app.tokens.mu.Lock()
	app.tokens.config.Enabled, app.tokens.config.Username = true, "preview-demo"
	app.tokens.mu.Unlock()
	seed := func() {
		now := time.Now().UTC()
		stamp := now.Format(time.RFC3339)
		total, daily, rank, cost := int64(1200000), int64(42000), int64(42), 1.25
		day := now.Format("2006-01-02")
		app.tokens.mu.Lock()
		app.tokens.state = TokensStateDocument{SchemaVersion: tokensStateSchemaVersion,
			Collector: TokensCollectorState{Status: "available", LastSuccessAt: &now, MissingFields: []string{}},
			LastGoodSnapshot: &TokensSnapshot{Source: "synthetic-preview", CollectedAt: now,
				Account:           TokensAccount{Username: "preview-demo", Visibility: "public", Rank: &rank},
				Totals:            TokensUsage{TotalTokens: &total, EstimatedCost: &cost},
				UpstreamRanges:    TokensRanges{ChartRange: TokensDateRange{Start: &day, End: &day}},
				HistoryWindowDays: 90, DailyRecords: []TokensDailyRecord{{Date: day, Usage: TokensUsage{TotalTokens: &daily}}},
			}}
		app.tokens.mu.Unlock()
		app.nodeMu.Lock()
		for id, node := range app.nodes {
			if id == "host-unseen" || id == "host-disabled" {
				continue
			}
			node.HasUpdate, node.LastSeen, node.LastUpdate, node.CollectedAt = true, now, now, now
			node.ProtocolMode, node.IdentityStatus, node.Restored = "device_v2", "unknown", false
			if id == "host-stale" {
				node.LastSeen = now.Add(-45 * time.Second)
			}
			if id == "host-offline" {
				node.LastSeen = now.Add(-90 * time.Second)
			}
			if id != "remote" {
				node.Stats = AgentStats{CPU: 23, MemoryTotal: 16000000000, MemoryUsed: 7500000000,
					HDDTotal: 1000000000000, HDDUsed: 370000000000, NetworkRatesObserved: true,
					NetworkRX: 18000000, NetworkTX: 2200000}
			}
		}
		virtual := app.nodes["remote"]
		virtual.CollectionContext = &contracts.CollectionContext{ClientType: "virtual", ExecutionLocation: "preview-host",
			Collectors: map[string]contracts.CollectionSourceContext{
				"unifi":    {TargetID: "gateway-a", Sources: []string{"remote_api"}},
				"easytier": {TargetID: "mesh-a", Sources: []string{"push"}},
			}}
		wans := []UniFiAPIWAN{
			{Name: stringPointer("WAN 1"), Interface: stringPointer("eth8"), ISP: stringPointer("Example carrier with a long synthetic name"), Role: stringPointer("active"), LinkState: stringPointer("up"), Online: previewBool(true)},
			{Name: stringPointer("WAN 2"), Interface: stringPointer("eth9"), Role: stringPointer("backup"), LinkState: stringPointer("up"), Online: previewBool(false)},
		}
		unifi := previewUniFi(stamp, wans)
		virtual.Extension.UniFi = &unifi
		for _, id := range []string{"host-a", "host-b", "host-c"} {
			local := previewUniFi(stamp, wans)
			app.nodes[id].Extension.UniFi = &local
		}
		mesh := previewEasyTier(stamp)
		virtual.Extension.EasyTier = &mesh
		localMesh := previewEasyTier(stamp)
		localMesh.Node.InstanceName = stringPointer("Preview mesh B")
		localMesh.Node.OverlayIPv4 = stringPointer("10.254.0.13")
		app.nodes["host-b"].Extension.EasyTier = &localMesh
		app.nodes["host-c"].Extension.Lucky = &LuckyStats{Status: LuckyStatusOK, Source: LuckySourceLocalAPI,
			Service: LuckyServiceStats{State: "running", ProcessRunning: previewBool(true)}, UpdatedAt: &stamp,
			WebServices: LuckyWebServicesStats{Total: 3, Status: LuckyStatusOK}}
		app.nodeMu.Unlock()
		data, _ := json.Marshal(map[string]any{"version": 1, "targets": []any{map[string]any{
			"target_id": "preview-keystone", "observed_at": stamp, "state": "running",
			"cameras": map[string]int{"online": 2, "total": 3}, "components": map[string]string{"reader": "running", "ai": "unknown"},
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
