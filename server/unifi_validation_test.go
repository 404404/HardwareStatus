package main

import (
	"encoding/json"
	"strconv"
	"strings"
	"testing"
	"time"
)

func unifiString(value string) *string  { return &value }
func unifiInt64(value int64) *int64     { return &value }
func unifiInt(value int) *int           { return &value }
func unifiFloat(value float64) *float64 { return &value }

func validUniFiFixture(profile string) UniFiStats {
	now := "2026-08-27T01:02:03Z"
	powerSupported := profile == "udw"
	powerSlots := 0
	var psuUnitCapacity, controllerReference, maxDeviceConsumption, absoluteMaxPoE *float64
	if powerSupported {
		powerSlots = 2
		psuUnitCapacity = unifiFloat(550)
		controllerReference = unifiFloat(550)
		maxDeviceConsumption = unifiFloat(532)
		absoluteMaxPoE = unifiFloat(420)
	}
	return UniFiStats{
		Configured: true, Profile: unifiString(profile),
		Transport: UniFiTransportStats{Status: UniFiTransportAvailable, LastAttempt: &now, LastSuccess: &now},
		System: &UniFiSystemStats{
			CPUUsageReason: unifiString("insufficient_delta"), CPUTemperatureC: unifiFloat(67.1), UptimeSeconds: unifiFloat(1234.5),
			Memory:      &UniFiMemoryStats{TotalBytes: unifiInt64(4096), AvailableBytes: unifiInt64(1024), FreeBytes: unifiInt64(512), BuffersBytes: unifiInt64(128), CachedBytes: unifiInt64(384), SwapTotalBytes: unifiInt64(0), SwapFreeBytes: unifiInt64(0), UsedBytes: unifiInt64(3072), UsedPercent: unifiFloat(75), AvailableSource: "mem_available"},
			LoadAverage: &UniFiLoadAverage{OneMinute: unifiFloat(0.1), FiveMinutes: unifiFloat(0.2), FifteenMinutes: unifiFloat(0.3)},
		},
		Fans:          []UniFiFanStats{{ID: "fan1", Supported: UniFiCapabilitySupported, Present: UniFiPresencePresent, Observed: true, RPM: unifiInt(0), State: UniFiObservationObservedZeroRPM}},
		Power:         &UniFiPowerProfile{Supported: powerSupported, PSUSlots: powerSlots, PSUUnitCapacityW: psuUnitCapacity, ControllerReferenceCapacityW: controllerReference, MaxDeviceConsumptionW: maxDeviceConsumption, AbsoluteMaxPoEBudgetW: absoluteMaxPoE, PowerProfiles: []UniFiPowerSourceProfile{}},
		PoE:           &UniFiPoEProfile{Supported: powerSupported, AbsoluteMaxPoEBudgetW: absoluteMaxPoE, PortMaxPowerW: map[string]float64{}},
		PowerSupplies: make([]UniFiPowerStats, 0),
		Storage:       UniFiStorageStats{NVMe: UniFiStorageCapability{Supported: UniFiCapabilityUnknown, Present: UniFiPresenceUnknown, Observed: false}},
		Diagnostics:   UniFiDiagnostics{CollectionStatus: "not_collected", Ignored: make([]UniFiIgnoredObservation, 0)},
		UpdatedAt:     &now, Stale: false, Error: nil,
	}
}

func validUniFiRPSFixture() *UniFiRPSStats {
	now := "2026-11-22T14:10:54Z"
	capabilities := &UniFiRPSCapabilities{
		SchemaVersion: 2, CanonicalSKU: "USP-RPS", DisplayName: "UniFi Redundant Power System", DeviceType: "rps",
		ManagementInterface: UniFiRPSManagementInterface{Type: "ethernet", Count: 1, Connector: "rj45", SpeedMbps: 1000, EvidenceID: "official-usp-rps-techspecs-20261123"},
		DCOutputs:           UniFiRPSDCOutputs{Complete: true, Items: make([]UniFiRPSDCOutput, 0, 6)},
		DCPowerRails: []UniFiRPSStaticRail{
			{ID: "rail-11v5", NominalVoltageV: 11.5, MaxCapacityW: 350, EvidenceID: "official-usp-rps-techspecs-20261123"},
			{ID: "rail-52v", NominalVoltageV: 52, MaxCapacityW: 600, EvidenceID: "official-usp-rps-techspecs-20261123"},
		},
	}
	ports := make([]UniFiRPSPort, 0, 6)
	for index := 1; index <= 6; index++ {
		state := "disconnected"
		active, delivering := false, false
		var protectedID, protectedModel *string
		voltage12V, current12V, power12V := 0.0, 0.0, 0.0
		voltage54V, current54V, power54V := 0.0, 0.0, 0.0
		if index == 4 {
			state = "connected_standby"
		}
		if index == 5 {
			state, active, delivering = "delivering_power", true, true
			protectedID, protectedModel = unifiString("protected-device-hd24"), unifiString("USW Pro HD 24")
			voltage12V, current12V, power12V = 11.471, 1.755, 21
		}
		if index == 6 {
			state, active, delivering = "delivering_power", true, true
			protectedID, protectedModel = unifiString("protected-device-promax24"), unifiString("USW Pro Max 24 PoE")
			voltage12V, current12V, power12V = 11.469, 1.065, 13
			voltage54V, current54V, power54V = 51.468, 1.29, 67
		}
		capabilities.DCOutputs.Items = append(capabilities.DCOutputs.Items, UniFiRPSDCOutput{
			Index: index, Kind: "dc_power_output", Label: "DC " + strconv.Itoa(index),
		})
		ports = append(ports, UniFiRPSPort{
			Index: index, ConnectionState: state, PowerActive: &active, PowerDelivering: &delivering,
			ProtectedDeviceID: protectedID, ProtectedDeviceModel: protectedModel,
			RelationshipStatus: map[bool]string{true: "matched", false: "not_observed"}[protectedID != nil], ObservedAt: &now,
			Output12V:      UniFiRPSBusOutput{VoltageV: &voltage12V, CurrentA: &current12V, PowerW: &power12V},
			Output54V:      UniFiRPSBusOutput{VoltageV: &voltage54V, CurrentA: &current54V, PowerW: &power54V},
			MeasuredPowerW: unifiFloat(power12V + power54V), PowerQuality: "measured_output_sum",
		})
	}
	return &UniFiRPSStats{
		SchemaVersion: 1, Source: "legacy_stat_device", Supported: true, CollectionStatus: "available", Observed: true,
		CollectedAt: &now, Stale: false, Devices: []UniFiRPSDevice{{
			DeviceID: unifiString("rps-device-01"), Model: unifiString("USP RPS"), LegacyModel: unifiString("USPRPS"),
			ModelID: unifiString("USP-RPS"), ModelProfileStatus: "known", Capabilities: capabilities, Status: "online",
			Firmware: unifiString("7.2.123"), IdentityStatus: "matched", TelemetryObserved: true, ObservedAt: &now, Stale: false,
			Ports:             ports,
			TotalOutputPowerW: unifiFloat(101), TotalOutputPowerQuality: "same_sample_port_sum",
		}},
	}
}

func TestUniFiValidationDisabledAndProfiles(t *testing.T) {
	disabled := NewNotReportedUniFiStats()
	if err := ValidateUniFiStats(&disabled); err != nil {
		t.Fatalf("disabled telemetry rejected: %v", err)
	}
	for _, profile := range []string{"udw", "ucg-max", "unknown", "auto", "udm-se", "future-console-9"} {
		stats := validUniFiFixture(profile)
		raw, err := json.Marshal(stats)
		if err != nil {
			t.Fatal(err)
		}
		decoded, err := DecodeUniFiStatsJSON(raw)
		if err != nil {
			t.Fatalf("%s valid fixture rejected: %v", profile, err)
		}
		expectedPower := profile == "udw"
		if decoded.Profile == nil || *decoded.Profile != profile || decoded.Fans[0].RPM == nil || *decoded.Fans[0].RPM != 0 || decoded.Fans[0].Present != UniFiPresencePresent || decoded.Power == nil || decoded.Power.Supported != expectedPower || decoded.PoE == nil || decoded.PoE.Supported != expectedPower {
			t.Fatalf("%s profile projection changed: %#v", profile, decoded)
		}
	}
}

func TestUniFiConfiguredHintIsBoundedAndModelAgnostic(t *testing.T) {
	for _, hint := range []string{"", "../udm-se", "UDM-SE", "udm_se", "udm--se", strings.Repeat("a", 65)} {
		stats := validUniFiFixture("auto")
		stats.Profile = unifiString(hint)
		if err := ValidateUniFiStats(&stats); err == nil {
			t.Errorf("unsafe profile hint %q accepted", hint)
		}
	}
}

func TestUniFiOptionalCPUTemperatureMayBeUnavailable(t *testing.T) {
	stats := validUniFiFixture("auto")
	stats.System.CPUTemperatureC = nil
	if err := ValidateUniFiStats(&stats); err != nil {
		t.Fatalf("valid observation without optional CPU temperature was rejected: %v", err)
	}
}

func TestUniFiAPIFailureAndSuccessProjectionRoundTrip(t *testing.T) {
	stats := validUniFiFixture("udw")
	now := "2026-08-27T01:02:03Z"
	status := 401
	stats.API = &UniFiAPIStats{
		Enabled: true, Status: "unavailable", LastAttempt: &now,
		LastSuccess: nil, Endpoints: []UniFiAPIEndpoint{{Name: "info", Status: "error", HTTPStatus: &status, Error: &ExtensionError{Code: "api_auth_failure", Message: "UniFi API authentication failed", Source: "unifi-api", Retryable: true, HTTPStatus: &status}}},
		Error: &ExtensionError{Code: "api_auth_failure", Message: "UniFi API authentication failed", Source: "unifi-api", Retryable: true, HTTPStatus: &status},
	}
	if err := ValidateUniFiStats(&stats); err != nil {
		t.Fatalf("API failure projection rejected: %v", err)
	}
	raw, err := json.Marshal(stats)
	if err != nil {
		t.Fatal(err)
	}
	decoded, err := DecodeUniFiStatsJSON(raw)
	if err != nil {
		t.Fatalf("API projection round trip rejected: %v", err)
	}
	if decoded.API == nil || decoded.API.Status != "unavailable" || decoded.API.Error == nil || decoded.API.Error.Code != "api_auth_failure" {
		t.Fatalf("API projection changed: %#v", decoded.API)
	}
}

func TestUniFiAPIDisabledArraysRemainEmpty(t *testing.T) {
	stats := NewNotReportedUniFiStats()
	disabled := "disabled"
	stats.API = &UniFiAPIStats{
		Enabled: false, Status: disabled, Endpoints: []UniFiAPIEndpoint{},
	}
	raw, err := json.Marshal(stats)
	if err != nil {
		t.Fatal(err)
	}
	decoded, err := DecodeUniFiStatsJSON(raw)
	if err != nil {
		t.Fatal(err)
	}
	if decoded.API == nil || decoded.API.Endpoints == nil {
		t.Fatal("disabled API endpoints must remain an empty array")
	}
}

func TestUniFiAPITelemetryProjectionAndPartialFailure(t *testing.T) {
	stats := validUniFiFixture("udw")
	now := "2026-08-27T01:02:03Z"
	status := 200
	stats.API = &UniFiAPIStats{
		Enabled: true, Status: "available", LastAttempt: &now, LastSuccess: &now,
		Endpoints: []UniFiAPIEndpoint{
			{Name: "info", Status: "ok", HTTPStatus: &status},
			{Name: "sites", Status: "ok", HTTPStatus: &status},
			{Name: "devices", Status: "ok", HTTPStatus: &status},
			{Name: "clients", Status: "ok", HTTPStatus: &status},
			{Name: "networks", Status: "ok", HTTPStatus: &status}, {Name: "legacy_stat_device", Status: "ok", HTTPStatus: &status}, {Name: "lags", Status: "ok", HTTPStatus: &status}, {Name: "topology", Status: "ok", HTTPStatus: &status}, {Name: "port_anomalies", Status: "ok", HTTPStatus: &status}, {Name: "wan_official", Status: "ok", HTTPStatus: &status}, {Name: "wan_enriched", Status: "ok", HTTPStatus: &status}, {Name: "wan_isp_status", Status: "ok", HTTPStatus: &status}, {Name: "wan_load_balance", Status: "ok", HTTPStatus: &status}, {Name: "wan_slas", Status: "ok", HTTPStatus: &status},
		},
		Summary: &UniFiAPISummary{Model: unifiString("UDW"), Firmware: unifiString("5.0.1"), ApplicationVersion: unifiString("9.1.2")},
		Telemetry: &UniFiAPITelemetry{
			Site:         &UniFiAPISite{IntegrationID: unifiString("uuid-1"), InternalReference: unifiString("default"), Name: unifiString("Main")},
			Identity:     &UniFiAPIIdentity{Model: unifiString("UDW"), DisplayName: unifiString("Gateway"), Firmware: unifiString("5.0.1"), Status: unifiString("online"), UptimeSeconds: unifiFloat(1234)},
			Controller:   &UniFiAPIController{ApplicationVersion: unifiString("9.1.2"), Build: unifiString("build-1"), UpdateAvailable: func() *bool { value := false; return &value }(), State: unifiString("healthy")},
			WANs:         []UniFiAPIWAN{{ID: unifiString("wan1"), NetworkGroup: unifiString("wan"), Role: unifiString("active"), ASN: unifiString("64500"), Name: unifiString("WAN1"), Interface: unifiString("eth0"), ISP: unifiString("Example ISP"), LinkState: unifiString("up"), Online: func() *bool { value := true; return &value }(), Speedtest: &UniFiAPISpeedtest{Observed: true, Timestamp: unifiString(now), LatencyMs: unifiFloat(2.5), DownloadMbps: unifiFloat(900), UploadMbps: unifiFloat(100)}, RxBPS: unifiInt64(0), TxBPS: unifiInt64(123)}},
			Uplinks:      []UniFiAPIUplink{{Name: unifiString("eth0"), LinkState: unifiString("up"), SpeedMbps: unifiFloat(1000), DeviceID: unifiString("udw-1"), ManagementIP: unifiString("192.168.1.1"), Model: unifiString("UDW"), DeviceType: unifiString("gateway"), Online: func() *bool { value := true; return &value }()}},
			Temperatures: []UniFiAPITemperature{{ID: "cpu", Label: "CPU", Celsius: 64.5, Source: "unifi-api"}},
			Clients:      &UniFiAPIClientSummary{Total: 2, Wired: unifiInt(1), Wireless: unifiInt(1), Observed: true},
			Devices:      &UniFiAPIDeviceSummary{Total: 2, Online: 2, Offline: 0, ByType: map[string]int{"gateway": 1, "switch": 1}},
			Networks:     &UniFiAPINetworkSummary{Total: 2, VLAN: 1},
		},
	}
	if err := ValidateUniFiStats(&stats); err != nil {
		t.Fatalf("API telemetry rejected: %v", err)
	}
	raw, err := json.Marshal(stats)
	if err != nil {
		t.Fatal(err)
	}
	decoded, err := DecodeUniFiStatsJSON(raw)
	if err != nil {
		t.Fatalf("API telemetry round trip rejected: %v", err)
	}
	if decoded.API == nil || decoded.API.Telemetry == nil || decoded.API.Telemetry.Site == nil || decoded.API.Telemetry.WANs[0].Speedtest == nil || *decoded.API.Telemetry.WANs[0].Speedtest.DownloadMbps != 900 || decoded.API.Telemetry.Uplinks[0].DeviceID == nil || *decoded.API.Telemetry.Uplinks[0].DeviceID != "udw-1" {
		t.Fatalf("API telemetry was not preserved: %#v", decoded.API)
	}

	partial := stats
	partial.API = &UniFiAPIStats{
		Enabled: true, Status: "partial", LastAttempt: &now, LastSuccess: &now,
		Endpoints: []UniFiAPIEndpoint{{Name: "info", Status: "ok", HTTPStatus: &status}, {Name: "devices", Status: "error", HTTPStatus: func() *int { value := 401; return &value }(), Error: &ExtensionError{Code: "api_auth_failure", Message: "UniFi API authentication failed", Source: "unifi-api", Retryable: true, HTTPStatus: func() *int { value := 401; return &value }()}}},
		Telemetry: &UniFiAPITelemetry{Identity: &UniFiAPIIdentity{Model: unifiString("UDW")}, WANs: []UniFiAPIWAN{}, Uplinks: []UniFiAPIUplink{}, Temperatures: []UniFiAPITemperature{}, Clients: nil, Devices: nil, Networks: nil},
		Error:     &ExtensionError{Code: "api_partial_failure", Message: "UniFi API returned a partial observation", Source: "unifi-api", Retryable: true},
	}
	if err := ValidateUniFiStats(&partial); err != nil {
		t.Fatalf("partial API telemetry rejected: %v", err)
	}
}

func TestUniFiRPSStaticCapabilitiesAndRuntimePowerRoundTrip(t *testing.T) {
	stats := validUniFiFixture("udw")
	now := "2026-11-22T14:10:54Z"
	status := 200
	stats.API = &UniFiAPIStats{
		Enabled: true, Status: "available", LastAttempt: &now, LastSuccess: &now,
		Endpoints: []UniFiAPIEndpoint{{Name: "info", Status: "ok", HTTPStatus: &status}},
	}
	stats.RPS = validUniFiRPSFixture()
	if err := ValidateUniFiStats(&stats); err != nil {
		t.Fatalf("valid RPS observation rejected: %v", err)
	}
	raw, err := json.Marshal(stats)
	if err != nil {
		t.Fatal(err)
	}
	if strings.Contains(string(raw), "power_source") || strings.Contains(string(raw), "ac_fault") || strings.Contains(string(raw), `"rails":`) {
		t.Fatalf("RPS output inferred an unqualified power-source/AC fault field: %s", raw)
	}
	decoded, err := DecodeUniFiStatsJSON(raw)
	if err != nil {
		t.Fatalf("RPS strict-schema round trip rejected: %v", err)
	}
	rps := decoded.RPS.Devices[0]
	if rps.TotalOutputPowerW == nil || *rps.TotalOutputPowerW != 101 || rps.TotalOutputPowerQuality != "same_sample_port_sum" {
		t.Fatalf("same-snapshot measured total changed: %#v", rps)
	}
	if len(rps.Capabilities.DCOutputs.Items) != 6 || rps.Capabilities.DCPowerRails[0].MaxCapacityW != 350 || rps.Capabilities.DCPowerRails[1].MaxCapacityW != 600 {
		t.Fatalf("static six-output/two-rail capability changed: %#v", rps.Capabilities)
	}
	if rps.Ports[3].ConnectionState != "connected_standby" || *rps.Ports[3].PowerDelivering || rps.Ports[4].ConnectionState != "delivering_power" || !*rps.Ports[4].PowerDelivering {
		t.Fatalf("standby and actual delivery were conflated: %#v", rps.Ports)
	}
	if rps.Ports[4].ProtectedDeviceID == nil || *rps.Ports[4].ProtectedDeviceID != "protected-device-hd24" || rps.Ports[5].ProtectedDeviceID == nil || *rps.Ports[5].ProtectedDeviceID != "protected-device-promax24" {
		t.Fatalf("exact protected-device relationships changed: %#v", rps.Ports)
	}
	badTotal := *decoded
	badTotal.RPS = sanitizeUniFiRPSStats(decoded.RPS)
	badTotal.RPS.Devices[0].TotalOutputPowerW = unifiFloat(100)
	if err := ValidateUniFiStats(&badTotal); err == nil {
		t.Fatal("mismatched same-snapshot total was accepted")
	}
	duplicatePort := *decoded
	duplicatePort.RPS = sanitizeUniFiRPSStats(decoded.RPS)
	duplicatePort.RPS.Devices[0].Ports[1].Index = duplicatePort.RPS.Devices[0].Ports[0].Index
	if err := ValidateUniFiStats(&duplicatePort); err == nil {
		t.Fatal("duplicate RPS output index was accepted")
	}
}

func TestUniFiUnknownRPSIdentityKeepsRuntimeWithoutStaticClaims(t *testing.T) {
	stats := validUniFiFixture("udw")
	now := "2026-11-22T14:10:54Z"
	status := 200
	stats.API = &UniFiAPIStats{Enabled: true, Status: "available", LastAttempt: &now, LastSuccess: &now, Endpoints: []UniFiAPIEndpoint{{Name: "info", Status: "ok", HTTPStatus: &status}}}
	stats.RPS = &UniFiRPSStats{
		SchemaVersion: 1, Source: "legacy_stat_device", Supported: true, CollectionStatus: "partial", Observed: true,
		CollectedAt: &now, Stale: true, Devices: []UniFiRPSDevice{{
			Model: unifiString("Unknown RPS identity"), ModelProfileStatus: "unknown", Status: "unknown", IdentityStatus: "unmatched",
			TelemetryObserved: false, Stale: true, Ports: []UniFiRPSPort{}, TotalOutputPowerQuality: "unavailable",
		}},
	}
	if err := ValidateUniFiStats(&stats); err != nil {
		t.Fatalf("unknown RPS identity should retain bounded observations: %v", err)
	}
	if stats.RPS.Devices[0].Capabilities != nil || stats.RPS.Devices[0].ModelID != nil || stats.RPS.Devices[0].TotalOutputPowerW != nil {
		t.Fatalf("unknown RPS identity received inferred static/runtime values: %#v", stats.RPS.Devices[0])
	}
}

func TestUniFiOptionalUnsupportedEndpointIsDiagnosticOnly(t *testing.T) {
	stats := validUniFiFixture("udw")
	now := "2026-08-27T01:02:03Z"
	status := 200
	unsupported := 404
	stats.API = &UniFiAPIStats{
		Enabled: true, Status: "available", LastAttempt: &now, LastSuccess: &now,
		Endpoints: []UniFiAPIEndpoint{
			{Name: "info", Required: true, Status: "ok", HTTPStatus: &status},
			{Name: "topology", Required: false, Status: "unsupported", HTTPStatus: &unsupported, Error: &ExtensionError{Code: "api_endpoint_unsupported", Message: "UniFi API endpoint is unsupported", Source: "unifi-api", Retryable: true, HTTPStatus: &unsupported}},
			{Name: "normalization", Required: true, Status: "ok", HTTPStatus: nil},
		},
	}
	if err := ValidateUniFiStats(&stats); err != nil {
		t.Fatalf("optional unsupported endpoint rejected: %v", err)
	}
	raw, err := json.Marshal(stats)
	if err != nil {
		t.Fatal(err)
	}
	decoded, err := DecodeUniFiStatsJSON(raw)
	if err != nil {
		t.Fatalf("optional unsupported endpoint round trip rejected: %v", err)
	}
	if decoded.API == nil || decoded.API.Status != "available" || len(decoded.API.Endpoints) != 3 {
		t.Fatalf("optional unsupported endpoint changed API status: %#v", decoded.API)
	}
	var found *UniFiAPIEndpoint
	for index := range decoded.API.Endpoints {
		if decoded.API.Endpoints[index].Name == "topology" {
			found = &decoded.API.Endpoints[index]
			break
		}
	}
	if found == nil || found.Required || found.Status != "unsupported" || found.HTTPStatus == nil || *found.HTTPStatus != 404 || found.Error == nil || found.Error.Code != "api_endpoint_unsupported" {
		t.Fatalf("optional unsupported endpoint diagnostics changed: %#v", decoded.API.Endpoints)
	}
}

func TestUniFiTargetIdentityEndpointIsAcceptedAndRetainsSiteInventory(t *testing.T) {
	stats := validUniFiFixture("udw")
	now := "2026-11-30T01:02:03Z"
	status := 200
	stats.API = &UniFiAPIStats{
		Enabled: true, Status: "partial", LastAttempt: &now, LastSuccess: &now,
		Endpoints: []UniFiAPIEndpoint{
			{Name: "info", Required: true, Status: "ok", HTTPStatus: &status},
			{Name: "sites", Required: true, Status: "ok", HTTPStatus: &status},
			{Name: "devices", Required: true, Status: "ok", HTTPStatus: &status},
			{Name: "target_identity", Required: true, Status: "error", Error: &ExtensionError{Code: "api_target_identity_unresolved", Message: "UniFi API gateway could not be matched to the SSH-authenticated device", Source: "unifi-api", Retryable: true}},
			{Name: "clients", Required: false, Status: "ok", HTTPStatus: &status},
			{Name: "normalization", Required: true, Status: "ok"},
		},
		Error: &ExtensionError{Code: "api_partial_failure", Message: "UniFi API returned a partial observation", Source: "unifi-api", Retryable: true},
	}
	if err := ValidateUniFiStats(&stats); err != nil {
		t.Fatalf("site observations with unresolved gateway identity must remain valid: %v", err)
	}
	raw, err := json.Marshal(stats)
	if err != nil {
		t.Fatal(err)
	}
	decoded, err := DecodeUniFiStatsJSON(raw)
	if err != nil {
		t.Fatalf("target identity endpoint contract rejected: %v", err)
	}
	var found bool
	for _, endpoint := range decoded.API.Endpoints {
		if endpoint.Name == "target_identity" {
			found = endpoint.Error != nil && endpoint.Error.Code == "api_target_identity_unresolved"
		}
	}
	if !found {
		t.Fatalf("target identity failure evidence was not retained: %#v", decoded.API.Endpoints)
	}
}

func TestUniFiNormalizationFailureCodeContractAndDiagnostics(t *testing.T) {
	now := "2026-11-26T00:00:00Z"
	stats := validUniFiFixture("ucg-max")
	stats.API = &UniFiAPIStats{
		Enabled: true, Status: "partial", LastAttempt: &now, LastSuccess: &now,
		Endpoints: []UniFiAPIEndpoint{
			{Name: "info", Required: true, Status: "ok"},
			{Name: "normalization", Required: true, Status: "error", Error: &ExtensionError{
				Code: "api_normalization_failure", Message: "UniFi API data could not be normalized",
				Source: "unifi-api", Retryable: true,
			}},
		},
		Error: &ExtensionError{Code: "api_partial_failure", Message: "UniFi API returned a partial observation", Source: "unifi-api", Retryable: true},
	}
	raw, err := json.Marshal(stats)
	if err != nil {
		t.Fatal(err)
	}
	decoded, err := DecodeUniFiStatsJSON(raw)
	if err != nil {
		t.Fatalf("normalization error did not satisfy the UniFi API contract: %v", err)
	}
	if decoded.API == nil || len(decoded.API.Endpoints) != 2 || decoded.API.Endpoints[1].Error == nil || decoded.API.Endpoints[1].Error.Code != "api_normalization_failure" {
		t.Fatalf("normalization error evidence was not preserved: %#v", decoded.API)
	}
	diagnostics := buildCollectionDiagnostics(ExtensionStats{UniFi: decoded}, nil)
	for _, diagnostic := range diagnostics {
		if diagnostic.Component == "api.endpoint" && diagnostic.Resource == "normalization" && diagnostic.Code == "api_normalization_failure" {
			return
		}
	}
	t.Fatalf("normalization failure was not mapped to an endpoint diagnostic: %#v", diagnostics)
}

func TestUniFiPerDevicePoEContractRoundTripAndIsolation(t *testing.T) {
	now := "2026-08-27T01:02:03Z"
	status := 200
	udwBudget := 420.0
	udwCurrent := 9.0
	xgBudget := 170.0
	xgCurrent := 7.0
	known := "known"
	stats := validUniFiFixture("udw")
	stats.API = &UniFiAPIStats{
		Enabled: true, Status: "available", LastAttempt: &now, LastSuccess: &now,
		Endpoints: []UniFiAPIEndpoint{{Name: "info", Status: "ok", HTTPStatus: &status}},
		Telemetry: &UniFiAPITelemetry{Devices: &UniFiAPIDeviceSummary{
			Total: 2, Online: 2, Offline: 0, ByType: map[string]int{"gateway": 1, "switch": 1},
			Items: []UniFiAPIDevice{
				{DeviceID: "udw-1", ModelProfileStatus: &known, Capabilities: &UniFiAPIDeviceCapabilities{PoE: &UniFiAPIDevicePoECapability{AbsoluteMaxPoEBudgetW: &udwBudget}}, PoE: &UniFiAPIDevicePoERuntime{CurrentPowerW: &udwCurrent, CurrentSource: "port_sum"}},
				{DeviceID: "xg-1", ModelProfileStatus: &known, Capabilities: &UniFiAPIDeviceCapabilities{PoE: &UniFiAPIDevicePoECapability{AbsoluteMaxPoEBudgetW: &xgBudget}}, PoE: &UniFiAPIDevicePoERuntime{CurrentPowerW: &xgCurrent, CurrentSource: "port_sum"}},
			},
		}},
	}
	if err := ValidateUniFiStats(&stats); err != nil {
		t.Fatalf("per-device PoE contract rejected: %v", err)
	}
	raw, err := json.Marshal(stats)
	if err != nil {
		t.Fatal(err)
	}
	decoded, err := DecodeUniFiStatsJSON(raw)
	if err != nil {
		t.Fatalf("per-device PoE contract round trip rejected: %v", err)
	}
	if decoded.API == nil || decoded.API.Telemetry == nil || decoded.API.Telemetry.Devices == nil || len(decoded.API.Telemetry.Devices.Items) != 2 {
		t.Fatalf("per-device inventory was not preserved: %#v", decoded.API)
	}
	if *decoded.API.Telemetry.Devices.Items[0].Capabilities.PoE.AbsoluteMaxPoEBudgetW != 420 || *decoded.API.Telemetry.Devices.Items[1].PoE.CurrentPowerW != 7 {
		t.Fatalf("per-device budget/current changed: %#v", decoded.API.Telemetry.Devices.Items)
	}
	duplicate := stats
	duplicate.API = &*stats.API
	duplicate.API.Telemetry = &*stats.API.Telemetry
	duplicate.API.Telemetry.Devices = &*stats.API.Telemetry.Devices
	duplicate.API.Telemetry.Devices.Items = append([]UniFiAPIDevice(nil), stats.API.Telemetry.Devices.Items...)
	duplicate.API.Telemetry.Devices.Items = append(duplicate.API.Telemetry.Devices.Items, duplicate.API.Telemetry.Devices.Items[0])
	if err := ValidateUniFiStats(&duplicate); err == nil {
		t.Fatal("duplicate device_id must be rejected")
	}
}

func TestUniFiAPIPortTelemetryRoundTripAndNoRawTable(t *testing.T) {
	stats := validUniFiFixture("udw")
	now := "2026-08-27T01:02:03Z"
	status := 200
	poePower := 3.32
	maxPoePower := 30.0
	peerCount := 1
	passthroughEnabled := true
	stats.API = &UniFiAPIStats{
		Enabled: true, Status: "available", LastAttempt: &now, LastSuccess: &now,
		Endpoints: []UniFiAPIEndpoint{{Name: "info", Status: "ok", HTTPStatus: &status}},
		Telemetry: &UniFiAPITelemetry{
			Identity: &UniFiAPIIdentity{Model: unifiString("UDW")},
			WANs:     []UniFiAPIWAN{}, Uplinks: []UniFiAPIUplink{}, Temperatures: []UniFiAPITemperature{},
			Ports:       []UniFiAPIPort{{DeviceID: "udw-1", PortIndex: 7, Name: unifiString("LAN 7"), Media: unifiString("2.5GE"), Roles: []string{"lan", "downstream", "poe_passthrough"}, Up: func() *bool { v := true; return &v }(), SpeedMbps: unifiFloat(2500), MaxSpeedMbps: unifiFloat(2500), RxBytes: unifiInt64(100), TxBytes: unifiInt64(200), RxBPS: unifiInt64(1000), TxBPS: unifiInt64(2000), PoE: &UniFiAPIPoE{Supported: func() *bool { v := true; return &v }(), PowerW: &poePower, MaxPowerW: &maxPoePower}, PoEPassthroughEnabled: &passthroughEnabled, PeerCount: &peerCount}},
			PortSummary: &UniFiAPIPortSummary{Total: 1, Up: 1, Down: 0, PoEActive: 1, PoETotalPowerW: &poePower},
			LAGs:        []UniFiAPILAG{}, Topology: nil, Anomalies: nil,
		},
		Error: nil,
	}
	if err := ValidateUniFiStats(&stats); err != nil {
		t.Fatalf("port telemetry rejected: %v", err)
	}
	raw, err := json.Marshal(stats)
	if err != nil {
		t.Fatal(err)
	}
	if strings.Contains(string(raw), "mac_table") || strings.Contains(string(raw), "mac_address") {
		t.Fatal("raw MAC table fields must not be projected")
	}
	decoded, err := DecodeUniFiStatsJSON(raw)
	if err != nil {
		t.Fatalf("port telemetry round trip rejected: %v", err)
	}
	if decoded.API == nil || decoded.API.Telemetry == nil || len(decoded.API.Telemetry.Ports) != 1 || decoded.API.Telemetry.Ports[0].MaxSpeedMbps == nil || decoded.API.Telemetry.Ports[0].PoE == nil || decoded.API.Telemetry.Ports[0].PoE.PowerW == nil || decoded.API.Telemetry.Ports[0].PoE.MaxPowerW == nil || decoded.API.Telemetry.Ports[0].PoEPassthroughEnabled == nil || !*decoded.API.Telemetry.Ports[0].PoEPassthroughEnabled {
		t.Fatalf("port telemetry was not preserved: %#v", decoded.API)
	}
}

func TestUniFiCatalogPortRolesRoundTrip(t *testing.T) {
	stats := syntheticUniFiAPIPortStats([]UniFiAPIPort{{
		DeviceID: "u6-iw-1", PortIndex: 1, Name: unifiString("Port 1"), Connector: unifiString("rj45"),
		Roles: []string{"lan", "downstream", "poe_passthrough"}, PoEIn: func() *bool { value := false; return &value }(),
		PoEOut: func() *bool { value := true; return &value }(),
	}})
	if err := ValidateUniFiStats(&stats); err != nil {
		t.Fatalf("Catalog port roles rejected: %v", err)
	}
	raw, err := json.Marshal(stats)
	if err != nil {
		t.Fatal(err)
	}
	decoded, err := DecodeUniFiStatsJSON(raw)
	if err != nil {
		t.Fatalf("Catalog port roles round trip rejected: %v", err)
	}
	if got := decoded.API.Telemetry.Ports[0].Roles; len(got) != 3 || got[1] != "downstream" || got[2] != "poe_passthrough" {
		t.Fatalf("Catalog port roles were not preserved: %#v", got)
	}
}

func TestUniFiStorageMediaCapabilitiesRoundTrip(t *testing.T) {
	stats := validUniFiFixture("udw")
	emmcCapacity := int64(16000000000)
	ssdCapacity := int64(128000000000)
	capacity := int64(128000000000)
	filesystemTotal := int64(109000000000)
	used := int64(106000000000)
	available := int64(3000000000)
	stats.Storage.SATA = &UniFiStorageCapability{
		Supported: UniFiCapabilitySupported, Present: UniFiPresencePresent,
		Observed: true, CapacityBytes: &capacity, FilesystemTotalBytes: &filesystemTotal,
		UsedBytes: &used, AvailableBytes: &available, UsagePercent: unifiFloat(97.25),
	}
	stats.Storage.TF = &UniFiStorageCapability{
		Supported: UniFiCapabilitySupported, Present: UniFiPresencePresent,
		Observed: false,
	}
	stats.Storage.EMMC = &UniFiStorageCapability{
		Supported: UniFiCapabilitySupported, Present: UniFiPresencePresent,
		Observed: false, CapacityBytes: &emmcCapacity,
	}
	stats.Storage.SSD = &UniFiStorageCapability{
		Supported: UniFiCapabilitySupported, Present: UniFiPresencePresent,
		Observed: false, CapacityBytes: &ssdCapacity,
	}
	stats.Storage.HDD = &UniFiStorageCapability{
		Supported: UniFiCapabilitySupported, Present: UniFiPresenceUnknown,
		Observed: false,
	}
	raw, err := json.Marshal(stats)
	if err != nil {
		t.Fatal(err)
	}
	decoded, err := DecodeUniFiStatsJSON(raw)
	if err != nil {
		t.Fatalf("storage capability payload rejected: %v", err)
	}
	if decoded.Storage.SATA == nil || decoded.Storage.SATA.CapacityBytes == nil || *decoded.Storage.SATA.CapacityBytes != capacity || decoded.Storage.SATA.FilesystemTotalBytes == nil || *decoded.Storage.SATA.FilesystemTotalBytes != filesystemTotal || decoded.Storage.SATA.UsedBytes == nil || *decoded.Storage.SATA.UsedBytes != used {
		t.Fatalf("SATA capability was not preserved: %#v", decoded.Storage.SATA)
	}
	if decoded.Storage.TF == nil || decoded.Storage.TF.Present != UniFiPresencePresent {
		t.Fatalf("TF capability was not preserved: %#v", decoded.Storage.TF)
	}
	if decoded.Storage.EMMC == nil || decoded.Storage.EMMC.CapacityBytes == nil || *decoded.Storage.EMMC.CapacityBytes != emmcCapacity {
		t.Fatalf("eMMC capability was not preserved: %#v", decoded.Storage.EMMC)
	}
	if decoded.Storage.SSD == nil || decoded.Storage.SSD.CapacityBytes == nil || *decoded.Storage.SSD.CapacityBytes != ssdCapacity {
		t.Fatalf("generic SSD capability was not preserved independently of SATA: %#v", decoded.Storage.SSD)
	}
	if decoded.Storage.HDD == nil || decoded.Storage.HDD.Supported != UniFiCapabilitySupported || decoded.Storage.HDD.Present != UniFiPresenceUnknown || decoded.Storage.HDD.Observed {
		t.Fatalf("HDD bay capability incorrectly implied disk presence: %#v", decoded.Storage.HDD)
	}
	bad := stats
	negative := int64(-1)
	bad.Storage.SATA = &UniFiStorageCapability{Supported: UniFiCapabilitySupported, Present: UniFiPresencePresent, CapacityBytes: &negative}
	if err := ValidateUniFiStats(&bad); err == nil {
		t.Fatal("negative storage capacity accepted")
	}
	tooMuch := int64(110000000000)
	bad.Storage.SATA = &UniFiStorageCapability{Supported: UniFiCapabilitySupported, Present: UniFiPresencePresent, FilesystemTotalBytes: &filesystemTotal, UsedBytes: &tooMuch}
	if err := ValidateUniFiStats(&bad); err == nil {
		t.Fatal("filesystem usage above total accepted")
	}
}

func TestUniFiStorageAcceptsLegacyClientWithoutAdditiveCapabilities(t *testing.T) {
	legacy := validUniFiFixture("udw")
	raw, err := json.Marshal(legacy)
	if err != nil {
		t.Fatal(err)
	}
	decoded, err := DecodeUniFiStatsJSON(raw)
	if err != nil {
		t.Fatalf("legacy storage object rejected after additive capability fields: %v", err)
	}
	if decoded.Storage.EMMC != nil || decoded.Storage.SSD != nil || decoded.Storage.HDD != nil {
		t.Fatalf("missing legacy fields must remain unavailable, got %#v", decoded.Storage)
	}
}

func TestUniFiPartialObservationIsValid(t *testing.T) {
	stats := validUniFiFixture("udw")
	stats.Diagnostics.CollectionStatus = "partial"
	if err := ValidateUniFiStats(&stats); err != nil {
		t.Fatalf("partial optional diagnostics should not invalidate generic telemetry: %v", err)
	}
}

func TestUniFiRejectsUnknownFieldsEnumsAndArrays(t *testing.T) {
	stats := validUniFiFixture("ucg-max")
	raw, _ := json.Marshal(stats)
	var object map[string]any
	if err := json.Unmarshal(raw, &object); err != nil {
		t.Fatal(err)
	}
	object["remote_command"] = "cat /etc/shadow"
	raw, _ = json.Marshal(object)
	_, err := DecodeUniFiStatsJSON(raw)
	assertValidationError(t, err, validationCodeUnknownField)
	if strings.Contains(err.Error(), "remote_command") {
		t.Fatalf("forbidden key leaked: %v", err)
	}
	stats = validUniFiFixture("ucg-max")
	stats.Fans[0].Present = "maybe"
	if err := ValidateUniFiStats(&stats); err == nil {
		t.Fatal("invalid presence enum accepted")
	}
	stats = validUniFiFixture("udw")
	stats.Fans = make([]UniFiFanStats, MaxUniFiFans+1)
	for index := range stats.Fans {
		stats.Fans[index] = UniFiFanStats{ID: "fan" + string(rune('a'+index)), Supported: UniFiCapabilitySupported, Present: UniFiPresenceUnknown, State: UniFiObservationNotObserved}
	}
	if err := ValidateUniFiStats(&stats); err == nil {
		t.Fatal("unbounded fan list accepted")
	}
}

func TestUniFiMalformedPayloadIsSafelyDegraded(t *testing.T) {
	payload := structuredUpdatePayload(t, "update-normal.json", nil)
	var fields map[string]json.RawMessage
	if err := json.Unmarshal(payload, &fields); err != nil {
		t.Fatal(err)
	}
	fields["unifi"] = json.RawMessage(`{"configured":true,"remote_command":"id"}`)
	payload, _ = json.Marshal(fields)
	_, extension, issues, err := decodeAgentUpdate(payload)
	if err != nil {
		t.Fatal(err)
	}
	if len(issues) != 1 || issues[0].Domain != "unifi" || extension.UniFi == nil || extension.UniFi.Profile == nil || *extension.UniFi.Profile != "unknown" {
		t.Fatalf("invalid UniFi payload was not safely isolated: issues=%#v domain=%#v", issues, extension.UniFi)
	}
	if err := ValidateUniFiStats(extension.UniFi); err != nil {
		t.Fatalf("safe degraded UniFi state is not persistable: %v", err)
	}
}

func TestUniFiTransportFailureAndDeviceStatusIsolation(t *testing.T) {
	stats := validUniFiFixture("udw")
	stats.Transport.Status = UniFiTransportUnavailable
	stats.Stale = true
	stats.System = nil
	stats.UpdatedAt = nil
	stats.Error = &ExtensionError{Code: "ssh_transport_failure", Message: "UniFi SSH transport is unavailable", Source: "unifi", Retryable: true}
	if err := ValidateUniFiStats(&stats); err != nil {
		t.Fatalf("structured transport failure rejected: %v", err)
	}
	base := newNotReportedExtensionStats()
	base.UniFi = &stats
	if extensionHasBusinessError(base) {
		t.Fatal("UniFi remote transport failure must not degrade the host device")
	}
	app := newTestApp(t, minimalTestConfig())
	connectNodeForUpdate(app, 71)
	if !app.updateAgent("s01", 71, AgentStats{CPU: 1}, base) {
		t.Fatal("fresh Device v2 update was rejected")
	}
	node := app.nodes["s01"]
	if node.IdentityError || node.Degraded {
		t.Fatalf("UniFi failure changed device identity or online state: %#v", node)
	}
}

func TestUniFiPersistenceRestoreAndStatsProjection(t *testing.T) {
	now := time.Date(2026, 8, 27, 1, 2, 3, 0, time.UTC)
	unifi := validUniFiFixture("ucg-max")
	hardware, docker, hermes := NewNotReportedHardwareStats(), NewNotReportedDockerStats(), NewNotReportedHermesStats()
	node := &NodeState{DeviceID: "device-alpha", ProtocolMode: "device_v2", HasUpdate: true, Extension: extensionSnapshotAt(ExtensionStats{ExtensionVersion: ExtensionSchemaVersion, Hardware: &hardware, Docker: &docker, Hermes: &hermes, UniFi: &unifi}, now)}
	persisted, err := persistedDeviceFromNode(&App{}, node, now)
	if err != nil {
		t.Fatal(err)
	}
	if _, ok := persisted.Domains["unifi"]; !ok {
		t.Fatalf("UniFi was not persisted: %#v", persisted.Domains)
	}
	restored := &NodeState{Extension: newNotReportedExtensionSnapshot(now)}
	if err := restorePersistedDeviceFields(restored, persisted); err != nil {
		t.Fatal(err)
	}
	if restored.Extension.UniFi == nil || restored.Extension.UniFi.Profile == nil || *restored.Extension.UniFi.Profile != "ucg-max" {
		t.Fatalf("UniFi was not restored: %#v", restored.Extension.UniFi)
	}
	forceExtensionStale(&restored.Extension)
	if !restored.Extension.UniFi.Stale || restored.Extension.UniFi.Error == nil {
		t.Fatalf("restored UniFi telemetry appeared fresh: %#v", restored.Extension.UniFi)
	}
	app := newTestApp(t, minimalTestConfig())
	app.nodes["s01"].Extension.UniFi = &unifi
	server := app.SnapshotStats()["servers"].([]any)[0].(map[string]any)
	if _, ok := server["unifi"].(*UniFiStats); !ok {
		t.Fatalf("stats omitted UniFi projection: %#v", server)
	}
}

func syntheticUniFiAPIPortStats(ports []UniFiAPIPort) UniFiStats {
	stats := validUniFiFixture("ucg-max")
	now := "2026-08-27T01:02:03Z"
	stats.API = &UniFiAPIStats{
		Enabled: true, Status: "available", LastAttempt: &now, LastSuccess: &now,
		Telemetry: &UniFiAPITelemetry{Ports: ports, WANs: []UniFiAPIWAN{}, Uplinks: []UniFiAPIUplink{}, Temperatures: []UniFiAPITemperature{}},
	}
	return stats
}

func syntheticUniFiPorts(count int) []UniFiAPIPort {
	ports := make([]UniFiAPIPort, count)
	for index := range ports {
		ports[index] = UniFiAPIPort{DeviceID: "device-" + string(rune('a'+index/64)), PortIndex: index%64 + 1}
	}
	return ports
}

func TestUniFiPayloadLimitAccommodatesQualifiedMultiDeviceReport(t *testing.T) {
	stats := validUniFiFixture("udw")
	now := "2026-08-27T01:02:03Z"
	status := 200
	ports := syntheticUniFiPorts(97)
	longText := strings.Repeat("qualified-port-observation-", 4)
	for index := range ports {
		port := &ports[index]
		port.Name = unifiString(longText)
		port.Media = unifiString("2.5GE")
		port.Connector = unifiString("rj45")
		port.Roles = []string{"lan", "downstream", "uplink"}
		port.PoEIn = func() *bool { value := false; return &value }()
		port.PoEOut = func() *bool { value := true; return &value }()
		port.PoEStandard = unifiString("poe+")
		port.ModelID = unifiString("USW-Pro-Max-16-PoE")
		port.ModelProfileStatus = unifiString("known")
		port.Enabled = func() *bool { value := true; return &value }()
		port.Up = func() *bool { value := true; return &value }()
		port.SpeedMbps = unifiFloat(2500)
		port.MaxSpeedMbps = unifiFloat(2500)
		port.Duplex = func() *bool { value := true; return &value }()
		port.Autoneg = func() *bool { value := true; return &value }()
		port.Uplink = func() *bool { value := false; return &value }()
		port.RxBytes = unifiInt64(100)
		port.TxBytes = unifiInt64(200)
		port.RxPackets = unifiInt64(10)
		port.TxPackets = unifiInt64(20)
		port.RxErrors = unifiInt64(0)
		port.TxErrors = unifiInt64(0)
		port.RxDropped = unifiInt64(0)
		port.TxDropped = unifiInt64(0)
		port.RxMulticast = unifiInt64(1)
		port.TxMulticast = unifiInt64(2)
		port.RxBroadcast = unifiInt64(1)
		port.TxBroadcast = unifiInt64(2)
		port.RxBPS = unifiInt64(1000)
		port.TxBPS = unifiInt64(2000)
		port.RxUtilizationPct = unifiFloat(1.5)
		port.TxUtilizationPct = unifiFloat(2.5)
		port.PoE = &UniFiAPIPoE{
			Supported: func() *bool { value := true; return &value }(),
			Enabled:   func() *bool { value := true; return &value }(),
			Active:    func() *bool { value := true; return &value }(),
			State:     unifiString("active"), Mode: unifiString("poe+"), Class: unifiString("Class 4"),
			PowerW: unifiFloat(7.5), MaxPowerW: unifiFloat(30), VoltageV: unifiFloat(48), CurrentMA: unifiFloat(156),
			Good: func() *bool { value := true; return &value }(),
		}
		port.PeerCount = unifiInt(1)
	}
	stats.API = &UniFiAPIStats{
		Enabled: true, Status: "available", LastAttempt: &now, LastSuccess: &now,
		Endpoints: []UniFiAPIEndpoint{{Name: "info", Status: "ok", HTTPStatus: &status}},
		Telemetry: &UniFiAPITelemetry{Ports: ports, WANs: []UniFiAPIWAN{}, Uplinks: []UniFiAPIUplink{}, Temperatures: []UniFiAPITemperature{}},
	}
	raw, err := json.Marshal(stats)
	if err != nil {
		t.Fatal(err)
	}
	if len(raw) <= 64*1024 {
		t.Fatalf("regression fixture must exceed the former 64 KiB cap: %d bytes", len(raw))
	}
	if len(raw) >= MaxUniFiPayloadBytes {
		t.Fatalf("regression fixture must remain within the bounded limit: %d bytes", len(raw))
	}
	if _, err := DecodeUniFiStatsJSON(raw); err != nil {
		t.Fatalf("qualified multi-device report rejected: %v", err)
	}
	over := append(append([]byte(nil), raw...), []byte(strings.Repeat(" ", MaxUniFiPayloadBytes-len(raw)+1))...)
	_, tooLargeErr := DecodeUniFiStatsJSON(over)
	assertValidationError(t, tooLargeErr, validationCodePayloadTooLarge)
}

func TestUniFiQSFP28ConnectorIsAccepted(t *testing.T) {
	connector := "qsfp28"
	stats := syntheticUniFiAPIPortStats([]UniFiAPIPort{{DeviceID: "device-a", PortIndex: 1, Connector: &connector}})
	if err := ValidateUniFiStats(&stats); err != nil {
		t.Fatalf("qsfp28 connector rejected: %v", err)
	}
	raw, err := json.Marshal(stats)
	if err != nil {
		t.Fatal(err)
	}
	decoded, err := DecodeUniFiStatsJSON(raw)
	if err != nil {
		t.Fatalf("qsfp28 connector decode rejected: %v", err)
	}
	if decoded.API == nil || decoded.API.Telemetry == nil || decoded.API.Telemetry.Ports[0].Connector == nil || *decoded.API.Telemetry.Ports[0].Connector != "qsfp28" {
		t.Fatalf("qsfp28 connector was not preserved: %#v", decoded.API)
	}
}

func TestUniFiSitePortObservationLimitAndUniqueJoinKey(t *testing.T) {
	for _, count := range []int{64, 65, 97, MaxUniFiSitePortObservations} {
		stats := syntheticUniFiAPIPortStats(syntheticUniFiPorts(count))
		if err := ValidateUniFiStats(&stats); err != nil {
			t.Fatalf("port count %d rejected: %v", count, err)
		}
	}

	over := syntheticUniFiAPIPortStats(syntheticUniFiPorts(MaxUniFiSitePortObservations + 1))
	assertValidationError(t, ValidateUniFiStats(&over), validationCodeInvalidValue)

	duplicate := syntheticUniFiAPIPortStats([]UniFiAPIPort{
		{DeviceID: "device-a", PortIndex: 1},
		{DeviceID: "device-a", PortIndex: 1},
	})
	duplicateErr := ValidateUniFiStats(&duplicate)
	assertValidationError(t, duplicateErr, validationCodeInvalidValue)
	duplicateValidation, ok := duplicateErr.(*ExtensionValidationError)
	if !ok || duplicateValidation.Field != "unifi.api.telemetry.ports" || duplicateValidation.Message != "contains duplicate device_id and port_idx" {
		t.Fatalf("duplicate port key diagnostics changed: %#v", duplicateErr)
	}

	invalidIndex := syntheticUniFiAPIPortStats([]UniFiAPIPort{{DeviceID: "device-a", PortIndex: 0}})
	invalidIndexErr := ValidateUniFiStats(&invalidIndex)
	assertValidationError(t, invalidIndexErr, validationCodeInvalidValue)
	invalidIndexValidation, ok := invalidIndexErr.(*ExtensionValidationError)
	if !ok || invalidIndexValidation.Field != "unifi.api.telemetry.ports[0].port_idx" {
		t.Fatalf("invalid port index field changed: %#v", invalidIndexErr)
	}

	malformedID := syntheticUniFiAPIPortStats([]UniFiAPIPort{{DeviceID: "", PortIndex: 1}})
	malformedIDErr := ValidateUniFiStats(&malformedID)
	assertValidationError(t, malformedIDErr, validationCodeInvalidValue)
	malformedIDValidation, ok := malformedIDErr.(*ExtensionValidationError)
	if !ok || malformedIDValidation.Field != "unifi.api.telemetry.ports[0].device_id" {
		t.Fatalf("malformed device id field changed: %#v", malformedIDErr)
	}

	raw, err := json.Marshal(syntheticUniFiAPIPortStats(syntheticUniFiPorts(97)))
	if err != nil {
		t.Fatal(err)
	}
	if _, err := DecodeUniFiStatsJSON(raw); err != nil {
		t.Fatalf("97-port strict JSON fixture rejected: %v", err)
	}
}
