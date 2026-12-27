package main

import (
	"fmt"
	"testing"
)

func BenchmarkTopologySnapshotStats(b *testing.B) {
	benchmarkSnapshot(b, func(app *App) {
		topology := &Topology{Version: 1, Nodes: []TopologyNode{
			{ID: "internet", Type: "internet", DisplayName: "Internet"},
			{ID: "site", Type: "site", DisplayName: "Site", Parent: "internet"},
		}}
		for i := 0; i < 10; i++ {
			id := fmt.Sprintf("host-%02d", i)
			topology.Nodes = append(topology.Nodes, TopologyNode{ID: id, Type: "device", DisplayName: id,
				Parent: "site", Bindings: []TopologyBinding{{DeviceID: id}}})
		}
		for i := 0; i < 20; i++ {
			id := fmt.Sprintf("service-%02d", i)
			topology.Nodes = append(topology.Nodes, TopologyNode{ID: id, Type: "service", DisplayName: id,
				Parent: fmt.Sprintf("host-%02d", i%10), Collector: "easytier", TargetID: id})
		}
		app.topology = topology
	})
}
