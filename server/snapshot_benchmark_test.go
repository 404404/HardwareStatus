package main

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/cppla/serverstatus/server/contracts"
)

// Shared with the 3.2 baseline for a comparable projection and encoding benchmark.
func benchmarkSnapshot(b *testing.B, configure func(*App)) {
	b.Helper()
	dir := b.TempDir()
	devices := make([]contracts.RegistryDevice, 10)
	for i := range devices {
		devices[i] = testRegistryDevice(fmt.Sprintf("host-%02d", i), fmt.Sprintf("Host %02d", i), i, true, "device_v2", nil)
	}
	write := func(name string, value any) string {
		data, err := json.Marshal(value)
		if err != nil {
			b.Fatal(err)
		}
		path := filepath.Join(dir, name)
		if err := os.WriteFile(path, data, 0600); err != nil {
			b.Fatal(err)
		}
		return path
	}
	config := write("config.json", ConfigDocument{"servers": []any{}, "monitors": []any{}, "sslcerts": []any{}})
	registry := write("registry.json", testRegistry(devices...))
	mapping := write("mapping.json", contracts.LegacyMappingDocument{Version: 1})
	app, err := NewApp(Options{ConfigPath: config, RegistryPath: registry, LegacyMappingPath: mapping,
		StatsPath: filepath.Join(dir, "stats.json"), PersistencePath: filepath.Join(dir, "state.json"),
		TokensStatePath: filepath.Join(dir, "tokens.json"), WebDir: dir, AdminToken: "test-benchmark"})
	if err != nil {
		b.Fatal(err)
	}
	defer app.Close()
	for _, node := range app.nodes {
		node.HasUpdate, node.LastSeen, node.CollectedAt = true, time.Now(), time.Now()
		node.ProtocolMode, node.IdentityStatus = "device_v2", "matched"
		node.Stats = AgentStats{CPU: 25, MemoryTotal: 16000000000, MemoryUsed: 8000000000,
			HDDTotal: 1000000000000, HDDUsed: 500000000000, NetworkIn: 1000, NetworkOut: 2000}
	}
	if configure != nil {
		configure(app)
	}
	data, err := json.Marshal(app.SnapshotStats())
	if err != nil {
		b.Fatal(err)
	}
	b.ReportAllocs()
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		if _, err := json.Marshal(app.SnapshotStats()); err != nil {
			b.Fatal(err)
		}
	}
	b.StopTimer()
	b.ReportMetric(float64(len(data)), "response_bytes")
}

func BenchmarkSnapshotStats(b *testing.B) { benchmarkSnapshot(b, nil) }
