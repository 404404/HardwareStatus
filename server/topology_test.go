package main

import (
	"encoding/json"
	"strings"
	"testing"

	"github.com/cppla/serverstatus/server/contracts"
)

func topologyTestRegistry() *contracts.DeviceRegistry {
	return &contracts.DeviceRegistry{Devices: []contracts.RegistryDevice{
		{ID: "host-a", ClientType: "physical"},
		{ID: "remote", ClientType: "virtual", AllowedTargets: map[string][]string{"unifi": {"gateway-a"}, "easytier": {"mesh-a"}}},
	}}
}

const topologyTestDocument = `{"version":1,"nodes":[
 {"id":"internet","type":"internet","display_name":"Internet","order":0},
 {"id":"site-a","type":"site","display_name":"Site A","parent":"internet","subnets":["192.0.2.0/24","2001:db8::/64"],"order":1},
 {"id":"gateway","type":"gateway","display_name":"Gateway","parent":"site-a","collector":"unifi","target_id":"gateway-a","bindings":[{"device_id":"remote"},{"device_id":"host-a"}],"addresses":["192.0.2.1"],"order":2},
 {"id":"host","type":"device","display_name":"Host","parent":"gateway","bindings":[{"device_id":"host-a"}],"order":3},
 {"id":"mesh","type":"service","display_name":"Mesh","parent":"gateway","collector":"easytier","target_id":"mesh-a","bindings":[{"device_id":"remote"}],"order":4}
]}`

func TestTopologyValidationAndMigration(t *testing.T) {
	registry := topologyTestRegistry()
	topology, err := DecodeTopology([]byte(topologyTestDocument), registry)
	if err != nil || len(topology.Nodes) != 5 {
		t.Fatalf("valid topology: %v", err)
	}
	cases := map[string]string{
		"duplicate id":     strings.Replace(topologyTestDocument, `"id":"host"`, `"id":"gateway"`, 1),
		"unknown parent":   strings.Replace(topologyTestDocument, `"parent":"gateway"`, `"parent":"missing"`, 1),
		"cycle":            strings.Replace(topologyTestDocument, `"parent":"internet"`, `"parent":"gateway"`, 1),
		"virtual host":     strings.Replace(topologyTestDocument, `"device_id":"host-a"}],"order":3`, `"device_id":"remote"}],"order":3`, 1),
		"wrong target":     strings.Replace(topologyTestDocument, `"target_id":"gateway-a"`, `"target_id":"other"`, 1),
		"bad IP":           strings.Replace(topologyTestDocument, `"192.0.2.1"`, `"not-an-ip"`, 1),
		"unknown field":    strings.Replace(topologyTestDocument, `"version":1`, `"version":1,"unexpected":true`, 1),
		"future version":   strings.Replace(topologyTestDocument, `"version":1`, `"version":2`, 1),
		"duplicate target": strings.Replace(topologyTestDocument, `"collector":"easytier","target_id":"mesh-a"`, `"collector":"unifi","target_id":"gateway-a"`, 1),
	}
	for name, document := range cases {
		t.Run(name, func(t *testing.T) {
			if _, err := DecodeTopology([]byte(document), registry); err == nil {
				t.Fatal("invalid topology accepted")
			}
		})
	}
	if empty, err := DecodeTopology([]byte(`{"version":1,"nodes":[]}`), nil); err != nil || len(empty.Nodes) != 0 {
		t.Fatal("empty topology must remain compatible")
	}
	draft := `{"version":0,"nodes":[{"id":"internet","type":"internet","name":"Internet","order":0}]}`
	migrated, err := DecodeTopology([]byte(draft), registry)
	if err != nil || migrated.Version != 1 || migrated.Nodes[0].DisplayName != "Internet" {
		t.Fatalf("draft migration: %v", err)
	}
	raw, _ := json.Marshal(migrated)
	if _, err := DecodeTopology(raw, registry); err != nil {
		t.Fatalf("round trip: %v", err)
	}
}

func TestNetworkRatePresence(t *testing.T) {
	for _, tc := range []struct {
		payload  string
		observed bool
	}{
		{`{}`, false}, {`{"network_rx":null,"network_tx":0}`, false},
		{`{"network_rx":0,"network_tx":0}`, true}, {`{"network_rx":100,"network_tx":200}`, true},
		{`{"network_rx":-1,"network_tx":0}`, false},
	} {
		stats, _, _, err := decodeAgentUpdate([]byte(tc.payload))
		if err != nil || stats.NetworkRatesObserved != tc.observed {
			t.Fatalf("presence %s: %v", tc.payload, err)
		}
	}
}

func TestTopologyRejectsAmbiguousCollectorBinding(t *testing.T) {
	doc := `{"version":1,"nodes":[
	 {"id":"internet","type":"internet","display_name":"Internet"},
	 {"id":"a","type":"gateway","display_name":"A","parent":"internet","collector":"unifi","target_id":"a","bindings":[{"device_id":"host-a"}]},
	 {"id":"b","type":"gateway","display_name":"B","parent":"internet","collector":"unifi","target_id":"b","bindings":[{"device_id":"host-a"}]}
	]}`
	if _, err := DecodeTopology([]byte(doc), topologyTestRegistry()); err == nil {
		t.Fatal("one collector projection cannot identify two targets")
	}
}
