package main

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/cppla/serverstatus/server/contracts"
)

func validEasyTierFixture() EasyTierStats {
	stats := newEmptyEasyTierStats(EasyTierHealthy, EasyTierSourceCLI, nil)
	updatedAt := "2026-08-10T12:00:00Z"
	instanceName := "fixture-node"
	stats.Node.State = "running"
	stats.Node.InstanceName = &instanceName
	stats.UpdatedAt = &updatedAt
	stats.Peers = EasyTierPeerStats{Total: 2, Direct: 1, Relay: 1}
	stats.Routes.Total = 1
	stats.Traffic = EasyTierTrafficStats{BytesRX: 10, BytesTX: 20, BytesForwarded: 5}
	return stats
}

func readEasyTierV27Fixture(t *testing.T) []byte {
	t.Helper()
	data, err := os.ReadFile(filepath.Join("..", "testdata", "easytier", "easytier-v27-actual.json"))
	if err != nil {
		t.Fatal(err)
	}
	return data
}

func TestEasyTierStrictValidationAndSanitization(t *testing.T) {
	stats := validEasyTierFixture()
	raw, err := json.Marshal(stats)
	if err != nil {
		t.Fatal(err)
	}
	decoded, err := DecodeEasyTierStatsJSON(raw)
	if err != nil {
		t.Fatal(err)
	}
	if decoded.Peers.Direct != 1 || decoded.Traffic.BytesTX != 20 {
		t.Fatalf("projection was lost: %#v", decoded)
	}

	var object map[string]any
	if err := json.Unmarshal(raw, &object); err != nil {
		t.Fatal(err)
	}
	object["rpc_portal"] = "127.0.0.1:15888"
	raw, _ = json.Marshal(object)
	_, err = DecodeEasyTierStatsJSON(raw)
	assertValidationError(t, err, validationCodeUnknownField)
	if strings.Contains(err.Error(), "rpc_portal") {
		t.Fatalf("forbidden field leaked: %v", err)
	}

	stats = validEasyTierFixture()
	stats.Traffic.Samples = []EasyTierMetricSample{{Name: "peer_rpc_client_rx", Value: 1, Labels: map[string]string{"1method": "invalid"}}}
	if err := ValidateEasyTierStats(&stats); err == nil {
		t.Fatal("metric label key outside the Client allowlist was accepted")
	}
	stats = validEasyTierFixture()
	secret := "token=must-not-appear"
	stats.Node.InstanceName = &secret
	raw, _ = json.Marshal(stats)
	decoded, err = DecodeEasyTierStatsJSON(raw)
	if err != nil {
		t.Fatal(err)
	}
	if *decoded.Node.InstanceName != RedactedValue {
		t.Fatalf("secret-like value was not redacted: %q", *decoded.Node.InstanceName)
	}
}

func TestEasyTierReporterMetadataDecodesAndValidates(t *testing.T) {
	reportID := "9346b39a-6a28-4e5e-9079-6a0a8b30296d"
	receivedAt := "2026-12-08T10:11:12Z"
	stats := validEasyTierFixture()
	stats.Source = EasyTierSourceReporter
	stats.Reporting = &EasyTierReporting{
		SourceID: "site-68-easytier", ReportID: &reportID, ReceivedAt: &receivedAt,
		LastAttemptAt: &receivedAt, LastSuccessAt: &receivedAt,
		LastAttemptStatus: "healthy", StaleAfterSeconds: 180,
	}
	raw, err := json.Marshal(stats)
	if err != nil {
		t.Fatal(err)
	}
	decoded, err := DecodeEasyTierStatsJSON(raw)
	if err != nil {
		t.Fatalf("valid Reporter projection was rejected: %v", err)
	}
	if decoded.Reporting == nil || decoded.Reporting.SourceID != "site-68-easytier" ||
		decoded.Reporting.ReportID == nil || *decoded.Reporting.ReportID != reportID ||
		decoded.Reporting.StaleAfterSeconds != 180 {
		t.Fatalf("Reporter metadata was not retained: %#v", decoded.Reporting)
	}

	for name, mutate := range map[string]func(*EasyTierStats){
		"source-id":       func(value *EasyTierStats) { value.Reporting.SourceID = "../invalid" },
		"report-id":       func(value *EasyTierStats) { value.Reporting.ReportID = stringPointer("not-a-uuid") },
		"attempt-status":  func(value *EasyTierStats) { value.Reporting.LastAttemptStatus = "accepted" },
		"stale-threshold": func(value *EasyTierStats) { value.Reporting.StaleAfterSeconds = 59 },
		"timestamp":       func(value *EasyTierStats) { value.Reporting.ReceivedAt = stringPointer("not-a-time") },
	} {
		t.Run(name, func(t *testing.T) {
			invalid := stats
			copyOfReporting := *stats.Reporting
			invalid.Reporting = &copyOfReporting
			mutate(&invalid)
			if err := ValidateEasyTierStats(&invalid); err == nil {
				t.Fatal("invalid Reporter metadata was accepted")
			}
		})
	}
}

func TestEasyTierBoundedDetailCountsAcceptObservedSeventeenAndRejectMismatch(t *testing.T) {
	stats := validEasyTierFixture()
	peer := EasyTierPeer{PathState: "direct", Transport: "unknown", AddressFamily: "unknown"}
	stats.Peers = EasyTierPeerStats{Total: 17, DisplayedTotal: 16, Truncated: true, Direct: 17, Items: make([]EasyTierPeer, 16)}
	for index := range stats.Peers.Items {
		stats.Peers.Items[index] = peer
	}
	if err := ValidateEasyTierStats(&stats); err != nil {
		t.Fatalf("bounded 17-peer projection was rejected: %v", err)
	}
	raw, err := json.Marshal(stats)
	if err != nil {
		t.Fatal(err)
	}
	decoded, err := DecodeEasyTierStatsJSON(raw)
	if err != nil {
		t.Fatalf("new bounded EasyTier wire payload rejected: %v", err)
	}
	if decoded.Peers.DisplayedTotal != 16 || !decoded.Peers.Truncated {
		t.Fatalf("new bounded EasyTier metadata was not retained: %#v", decoded.Peers)
	}
	stats.Peers.Truncated = false
	if err := ValidateEasyTierStats(&stats); err == nil {
		t.Fatal("mismatched displayed peer count was accepted")
	}
}

func TestActualV27EasyTierPayloadWithoutCountMetadataRemainsCompatible(t *testing.T) {
	// This fixture was generated by the checked-out c4e3fd30e60843373594c936fb62e5908062f685
	// client test collector, not by the current collector/schema. Version 2.7
	// did not emit the displayed_total/truncated fields introduced by this change.
	decoded, err := DecodeEasyTierStatsJSON(readEasyTierV27Fixture(t))
	if err != nil {
		t.Fatalf("actual 2.7 EasyTier payload rejected: %v", err)
	}
	if decoded.Peers.Total != 1 || decoded.Routes.Total != 2 || decoded.Connectors.Total != 1 {
		t.Fatalf("actual 2.7 EasyTier payload changed during decode: %#v", decoded)
	}
	if decoded.Peers.DisplayedTotal != 0 || decoded.Peers.Truncated {
		t.Fatalf("absent legacy count metadata was fabricated: %#v", decoded.Peers)
	}
}
func TestEasyTierExplicitZeroCountMetadataCannotBypassValidation(t *testing.T) {
	raw := readEasyTierV27Fixture(t)
	var payload map[string]any
	if err := json.Unmarshal(raw, &payload); err != nil {
		t.Fatal(err)
	}
	peers, ok := payload["peers"].(map[string]any)
	if !ok {
		t.Fatal("compatibility fixture peers are invalid")
	}
	peers["displayed_total"] = 0
	peers["truncated"] = false
	raw, err := json.Marshal(payload)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := DecodeEasyTierStatsJSON(raw); err == nil {
		t.Fatal("explicit zero detail metadata bypassed count validation")
	}
}

func TestEasyTierDomainIsOptionalForBackwardCompatibility(t *testing.T) {
	stats := mustDecodeUpdate(t, "update-normal.json")
	if stats.EasyTier != nil {
		t.Fatal("legacy fixture unexpectedly has EasyTier")
	}
	if err := ValidateExtensionStats(stats); err != nil {
		t.Fatal(err)
	}

	payload := structuredUpdatePayload(t, "update-normal.json", nil)
	_, extension, issues, err := decodeAgentUpdate(payload)
	if err != nil {
		t.Fatal(err)
	}
	if len(issues) != 0 || extension.EasyTier == nil || extension.EasyTier.Status != EasyTierNotConfigured {
		t.Fatalf("missing EasyTier must be safe not_configured: issues=%#v stats=%#v", issues, extension.EasyTier)
	}
}

func TestEasyTierDetailedProjectionRejectsPublicAndInvalidValues(t *testing.T) {
	stats := validEasyTierFixture()
	peerID, overlay, hostname := "54321", "10.250.250.2", "<script>alert(1)</script>"
	latency, loss := 12.5, 0.1
	stats.Peers = EasyTierPeerStats{Total: 1, Direct: 1, Items: []EasyTierPeer{{PeerID: &peerID, OverlayIPv4: &overlay, Hostname: &hostname, PathState: "direct", Transport: "udp", AddressFamily: "ipv6", LatencyMS: &latency, LossRate: &loss}}}
	stats.Routes = EasyTierRouteStats{Total: 1, Items: []EasyTierRoute{{PeerID: &peerID, OverlayIPv4: &overlay, ProxyCIDRs: []string{"192.168.88.0/24"}, PathState: "direct"}}}
	stats.Connectors = EasyTierConnectorStats{Total: 1, Items: []EasyTierConnector{{Transport: "tcp", AddressFamily: "ipv6", Status: "connected"}}}
	if err := ValidateEasyTierStats(&stats); err != nil {
		t.Fatalf("valid detailed projection rejected: %v", err)
	}
	public := "8.8.8.8"
	stats.Peers.Items[0].OverlayIPv4 = &public
	if err := ValidateEasyTierStats(&stats); err == nil {
		t.Fatal("public peer overlay was accepted")
	}
}

func TestEasyTierZeroPeerKeepsIPv6UDPDirectNotObservable(t *testing.T) {
	stats := validEasyTierFixture()
	stats.Peers = EasyTierPeerStats{}
	raw, err := json.Marshal(stats)
	if err != nil {
		t.Fatal(err)
	}
	var projection map[string]any
	if err := json.Unmarshal(raw, &projection); err != nil {
		t.Fatal(err)
	}
	peers := projection["peers"].(map[string]any)
	if value, exists := peers["ipv6_udp_direct"]; !exists || value != nil {
		t.Fatalf("zero-peer IPv6 UDP Direct must remain explicit null, got %#v", peers)
	}
}

func TestRestoredEasyTierProjectionIsExplicitlyStale(t *testing.T) {
	stats := validEasyTierFixture()
	stats.Stale = false
	extension := ExtensionSnapshot{EasyTier: &stats}
	forceExtensionStale(&extension)
	if !extension.EasyTier.Stale || extension.EasyTier.Status != EasyTierStale {
		t.Fatalf("restored EasyTier state became fresh: %#v", extension.EasyTier)
	}
}

func TestEasyTierExpectationIsDiagnosticOnlyAndRequiresObservedRole(t *testing.T) {
	expectation := &contracts.EasyTierExpectation{AdministrativeRole: "site_router", NetworkName: "home-404", OverlayIPv4: "10.250.250.1", ProxyCIDRs: []string{"192.168.68.0/24"}}
	overlay, network, role := "10.250.250.1", "home-404", "site_router"
	stats := validEasyTierFixture()
	stats.Stale = false
	stats.Node.OverlayIPv4, stats.Node.NetworkName, stats.Node.AdministrativeRole = &overlay, &network, &role
	stats.Node.ProxyCIDRs = []string{"192.168.68.0/24"}
	projection := projectEasyTierExpectation(expectation, &stats).(map[string]any)
	if projection["result"] != "matched" {
		t.Fatalf("expected match, got %#v", projection)
	}
	stats.Node.AdministrativeRole = nil
	projection = projectEasyTierExpectation(expectation, &stats).(map[string]any)
	if projection["result"] != "not_observable" {
		t.Fatalf("missing observed role must not become a match: %#v", projection)
	}
}

func TestEasyTierExpectationUsesNodeProxyCIDRsWithoutPeriodicRoutes(t *testing.T) {
	expectation := &contracts.EasyTierExpectation{AdministrativeRole: "site_router", NetworkName: "home-404", OverlayIPv4: "10.250.250.1", ProxyCIDRs: []string{"192.168.68.0/24"}}
	overlay, network, role := "10.250.250.1", "home-404", "site_router"
	stats := validEasyTierFixture()
	stats.Stale = false
	stats.Node.OverlayIPv4, stats.Node.NetworkName, stats.Node.AdministrativeRole = &overlay, &network, &role
	stats.Node.ProxyCIDRs = []string{"192.168.68.0/24"}
	projection := projectEasyTierExpectation(expectation, &stats).(map[string]any)
	if projection["result"] != "matched" {
		t.Fatalf("node proxy CIDRs did not produce the expected comparison: %#v", projection)
	}
	stats.CommandStatus.RouteList.Status = EasyTierUnavailable
	projection = projectEasyTierExpectation(expectation, &stats).(map[string]any)
	if projection["result"] != "matched" {
		t.Fatalf("non-periodic route status affected node observation: %#v", projection)
	}
	stats.CommandStatus.RouteList.Status = EasyTierHealthy
	stats.CommandStatus.NodeInfo.Status = EasyTierUnavailable
	projection = projectEasyTierExpectation(expectation, &stats).(map[string]any)
	if projection["result"] != "not_observable" {
		t.Fatalf("failed node source became a comparison result: %#v", projection)
	}
	stats.CommandStatus.NodeInfo.Status = EasyTierHealthy
	stats.Stale = true
	projection = projectEasyTierExpectation(expectation, &stats).(map[string]any)
	if projection["result"] != "not_observable" {
		t.Fatalf("stale EasyTier state became a comparison result: %#v", projection)
	}
}

func TestEasyTierCIDRsRejectPrefixesThatEscapePrivateRanges(t *testing.T) {
	stats := validEasyTierFixture()
	stats.Node.ProxyCIDRs = []string{"10.0.0.1/0"}
	if err := ValidateEasyTierStats(&stats); err == nil {
		t.Fatal("CIDR spanning public address space was accepted")
	}
	stats = validEasyTierFixture()
	stats.Node.ProxyCIDRs = []string{"192.168.68.1/24"}
	raw, err := json.Marshal(stats)
	if err != nil {
		t.Fatal(err)
	}
	decoded, err := DecodeEasyTierStatsJSON(raw)
	if err != nil {
		t.Fatal(err)
	}
	if got := decoded.Node.ProxyCIDRs[0]; got != "192.168.68.0/24" {
		t.Fatalf("CIDR was not canonicalized: %q", got)
	}
}

func TestEasyTierExpectationBoundsObservedCIDRProjection(t *testing.T) {
	expectation := &contracts.EasyTierExpectation{AdministrativeRole: "site_router", NetworkName: "home-404", OverlayIPv4: "10.250.250.1"}
	overlay, network, role := "10.250.250.1", "home-404", "site_router"
	stats := validEasyTierFixture()
	stats.Stale = false
	stats.Node.OverlayIPv4, stats.Node.NetworkName, stats.Node.AdministrativeRole = &overlay, &network, &role
	for index := 0; index < 16; index++ {
		stats.Node.ProxyCIDRs = append(stats.Node.ProxyCIDRs, fmt.Sprintf("192.168.%d.0/24", index))
	}
	projection := projectEasyTierExpectation(expectation, &stats).(map[string]any)
	observed := projection["observed"].(map[string]any)["proxy_cidrs"].([]string)
	if len(observed) != 16 {
		t.Fatalf("observed CIDR projection exceeds its contract bound: %#v", observed)
	}
}

func TestEasyTierMetricSamplesPreserveLabelIdentityAndRejectSecrets(t *testing.T) {
	stats := validEasyTierFixture()
	stats.Traffic.Samples = []EasyTierMetricSample{
		{Name: "peer_rpc_client_rx", Value: 1, Labels: map[string]string{"method_name": "first"}},
		{Name: "peer_rpc_client_rx", Value: 2, Labels: map[string]string{"method_name": "second"}},
	}
	if err := ValidateEasyTierStats(&stats); err != nil {
		t.Fatalf("same metric name with distinct labels was rejected: %v", err)
	}
	stats.Traffic.Samples = append(stats.Traffic.Samples, EasyTierMetricSample{Name: "peer_rpc_client_rx", Value: 3, Labels: map[string]string{"method_name": "first"}})
	if err := ValidateEasyTierStats(&stats); err == nil {
		t.Fatal("duplicate name and labels was accepted")
	}
	stats = validEasyTierFixture()
	secret := "token=must-not-appear"
	stats.Node.Hostname = &secret
	raw, err := json.Marshal(stats)
	if err != nil {
		t.Fatal(err)
	}
	decoded, err := DecodeEasyTierStatsJSON(raw)
	if err != nil {
		t.Fatal(err)
	}
	if decoded.Node.Hostname == nil || *decoded.Node.Hostname != RedactedValue {
		t.Fatalf("secret-like node value was not redacted: %#v", decoded.Node.Hostname)
	}
}

func TestEasyTierValidationAcceptsOnlyRegisteredReporterSource(t *testing.T) {
	stats := validEasyTierFixture()
	stats.Source = EasyTierSourceReporter
	if err := ValidateEasyTierStats(&stats); err != nil {
		t.Fatalf("valid Reporter-backed EasyTier snapshot rejected: %v", err)
	}
	stats.Source = EasyTierSource("unexpected-source")
	if err := ValidateEasyTierStats(&stats); err == nil {
		t.Fatal("unregistered EasyTier source was accepted")
	}
}
