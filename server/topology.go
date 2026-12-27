package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"net"
	"regexp"
	"sort"

	"github.com/cppla/serverstatus/server/contracts"
)

const maxTopologyNodes = 1024

var topologyID = regexp.MustCompile(`^[a-z0-9][a-z0-9._-]{0,62}$`)

// Topology is operator owned. It never grants collection permissions.
type Topology struct {
	Version int            `json:"version"`
	Nodes   []TopologyNode `json:"nodes"`
}

type TopologyNode struct {
	ID          string            `json:"id"`
	Type        string            `json:"type"`
	DisplayName string            `json:"display_name"`
	LegacyName  string            `json:"name,omitempty"`
	Parent      string            `json:"parent,omitempty"`
	SiteID      string            `json:"site_id,omitempty"`
	Addresses   []string          `json:"addresses,omitempty"`
	Subnets     []string          `json:"subnets,omitempty"`
	Collector   string            `json:"collector,omitempty"`
	TargetID    string            `json:"target_id,omitempty"`
	Bindings    []TopologyBinding `json:"bindings,omitempty"`
	Order       int               `json:"order"`
	Visible     *bool             `json:"visible,omitempty"`
}

type TopologyBinding struct {
	// Bindings are in preference order. A fresh observation is preferred to stale data.
	DeviceID string `json:"device_id"`
}

// DecodeTopology accepts the current format and the initial draft's "name" field.
func DecodeTopology(data []byte, registry *contracts.DeviceRegistry) (*Topology, error) {
	if len(data) > maxRuntimeConfigBytes {
		return nil, errors.New("topology exceeds size limit")
	}
	var topology Topology
	decoder := json.NewDecoder(bytes.NewReader(data))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&topology); err != nil {
		return nil, errors.New("invalid topology document")
	}
	if !json.Valid(data) {
		return nil, errors.New("invalid topology document")
	}
	if topology.Version != 0 && topology.Version != 1 {
		return nil, errors.New("unsupported topology version")
	}
	for i := range topology.Nodes {
		node := &topology.Nodes[i]
		if topology.Version == 0 {
			if node.DisplayName != "" || node.LegacyName == "" {
				return nil, fmt.Errorf("node %d: invalid draft name", i)
			}
			node.DisplayName, node.LegacyName = node.LegacyName, ""
		} else if node.LegacyName != "" {
			return nil, fmt.Errorf("node %d: legacy name is not valid in version 1", i)
		}
	}
	topology.Version = 1
	if len(topology.Nodes) == 0 {
		return &topology, nil
	}
	if len(topology.Nodes) > maxTopologyNodes {
		return nil, errors.New("too many topology nodes")
	}
	devices := make(map[string]contracts.RegistryDevice)
	if registry != nil {
		for _, device := range registry.Devices {
			devices[device.ID] = device
		}
	}
	byID := make(map[string]*TopologyNode)
	for i := range topology.Nodes {
		node := &topology.Nodes[i]
		if !topologyID.MatchString(node.ID) || node.DisplayName == "" || len([]rune(node.DisplayName)) > 128 {
			return nil, fmt.Errorf("node %d: invalid identity", i)
		}
		if _, exists := byID[node.ID]; exists {
			return nil, fmt.Errorf("node %d: duplicate ID", i)
		}
		byID[node.ID] = node
	}
	roots := 0
	targets := make(map[string]bool)
	physicalBindings := make(map[string]bool)
	collectorBindings := make(map[string]string)
	for i := range topology.Nodes {
		node := &topology.Nodes[i]
		fail := func(reason string) (*Topology, error) { return nil, fmt.Errorf("node %d: %s", i, reason) }
		switch node.Type {
		case "internet":
			roots++
			if node.Parent != "" || node.SiteID != "" {
				return fail("internet cannot have a parent or site")
			}
		case "site", "gateway", "device", "service":
		default:
			return fail("invalid node type")
		}
		seen := map[string]bool{}
		for parent := node.Parent; parent != ""; {
			if seen[parent] || parent == node.ID {
				return fail("relationship cycle")
			}
			seen[parent] = true
			ancestor, ok := byID[parent]
			if !ok {
				return fail("unknown parent")
			}
			parent = ancestor.Parent
		}
		if node.Parent != "" {
			parent := byID[node.Parent].Type
			allowed := (node.Type == "site" && parent == "internet") ||
				(node.Type == "gateway" && (parent == "site" || parent == "internet")) ||
				(node.Type == "device" && (parent == "gateway" || parent == "site" || parent == "internet")) ||
				(node.Type == "service" && (parent == "device" || parent == "gateway" || parent == "site" || parent == "internet"))
			if !allowed {
				return fail("invalid parent type")
			}
		}
		if node.SiteID != "" {
			site, ok := byID[node.SiteID]
			if !ok || site.Type != "site" || node.Type == "site" {
				return fail("invalid site reference")
			}
			for parent := node.Parent; parent != ""; parent = byID[parent].Parent {
				if byID[parent].Type == "site" && parent != node.SiteID {
					return fail("conflicting site reference")
				}
			}
		}
		if len(node.Addresses) > 32 || (len(node.Addresses) > 0 && node.Type != "device" && node.Type != "gateway") {
			return fail("invalid addresses")
		}
		for _, address := range node.Addresses {
			if net.ParseIP(address) == nil {
				return fail("invalid address")
			}
		}
		if len(node.Subnets) > 32 || (len(node.Subnets) > 0 && node.Type != "site") {
			return fail("invalid subnets")
		}
		for _, subnet := range node.Subnets {
			if _, _, err := net.ParseCIDR(subnet); err != nil {
				return fail("invalid subnet")
			}
		}
		if len(node.Bindings) > 8 {
			return fail("too many bindings")
		}
		if node.Type == "internet" || node.Type == "site" {
			if len(node.Bindings) != 0 || node.Collector != "" || node.TargetID != "" {
				return fail("unexpected binding")
			}
		} else if node.Type == "device" {
			if len(node.Bindings) != 1 || node.Collector != "" || node.TargetID != "" {
				return fail("device requires one binding")
			}
		} else {
			if node.Type == "gateway" && node.Collector != "unifi" {
				return fail("gateway requires unifi collector")
			}
			if node.Type == "service" && node.Collector != "easytier" && node.Collector != "lucky" && node.Collector != "hermes" && node.Collector != "keystone" {
				return fail("invalid service collector")
			}
			if !topologyID.MatchString(node.TargetID) {
				return fail("target ID required")
			}
			key := node.Collector + "/" + node.TargetID
			if targets[key] {
				return fail("duplicate target")
			}
			targets[key] = true
			if node.Collector == "keystone" && len(node.Bindings) > 0 {
				return fail("keystone requires a verified adapter")
			}
		}
		bound := map[string]bool{}
		for _, binding := range node.Bindings {
			device, ok := devices[binding.DeviceID]
			if !ok || bound[binding.DeviceID] {
				return fail("unknown or duplicate device binding")
			}
			bound[binding.DeviceID] = true
			if node.Type == "device" && physicalBindings[binding.DeviceID] {
				return fail("duplicate physical device")
			}
			if node.Type == "device" {
				physicalBindings[binding.DeviceID] = true
			}
			if node.Type == "device" && device.ClientType == "virtual" {
				return fail("virtual client is not a physical device")
			}
			if node.Type != "device" && device.ClientType == "virtual" {
				found := false
				for _, target := range device.AllowedTargets[node.Collector] {
					if target == node.TargetID {
						found = true
					}
				}
				if !found {
					return fail("target is not registered for virtual client")
				}
			}
			// A device projection has one domain per collector. It cannot prove
			// two different targets for the same collector at the same time.
			if node.Type != "device" {
				key := binding.DeviceID + "/" + node.Collector
				if previous, exists := collectorBindings[key]; exists && previous != node.TargetID {
					return fail("collector binding used for multiple targets")
				}
				collectorBindings[key] = node.TargetID
			}
		}
	}
	if roots != 1 {
		return nil, errors.New("topology requires one internet node")
	}
	sort.SliceStable(topology.Nodes, func(i, j int) bool {
		if topology.Nodes[i].Order != topology.Nodes[j].Order {
			return topology.Nodes[i].Order < topology.Nodes[j].Order
		}
		return topology.Nodes[i].ID < topology.Nodes[j].ID
	})
	return &topology, nil
}

func (a *App) loadTopology() {
	if a.opts.TopologyPath == "" {
		return
	}
	data, err := secureReadBoundedDocument(a.opts.TopologyPath, maxRuntimeConfigBytes)
	if err == nil {
		a.topology, err = DecodeTopology(data, a.registry)
	}
	if err != nil {
		a.topologyError = "invalid_or_unavailable"
		a.logger.Printf("topology configuration: %s", a.topologyError)
	}
}
