package contracts

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

var fixtureNow = time.Date(2026, 7, 29, 0, 0, 0, 0, time.UTC)

func fixture(t *testing.T, category, name string) []byte {
	t.Helper()
	path := filepath.Join("..", "..", "testdata", "multi_device", category, name)
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	return data
}

func boolPointer(value bool) *bool {
	return &value
}

func stringPointer(value string) *string {
	return &value
}

func TestRegistryFixturesAndStableOrdering(t *testing.T) {
	for _, name := range []string{
		"registry-single.json",
		"registry-four.json",
		"registry-legacy-only.json",
		"registry-v2-only.json",
		"registry-cutover-legacy.json",
		"registry-cutover-v2.json",
		"registry-order-tie.json",
		"registry-16.json",
	} {
		t.Run(name, func(t *testing.T) {
			registry, err := DecodeRegistry(fixture(t, "valid", name), fixtureNow)
			if err != nil {
				t.Fatal(err)
			}
			for index := 1; index < len(registry.Devices); index++ {
				previous, current := registry.Devices[index-1], registry.Devices[index]
				if previous.Order > current.Order ||
					(previous.Order == current.Order && previous.ID >= current.ID) {
					t.Fatalf("registry is not stably sorted: %s then %s", previous.ID, current.ID)
				}
			}
		})
	}
	registry, err := DecodeRegistry(fixture(t, "valid", "registry-order-tie.json"), fixtureNow)
	if err != nil {
		t.Fatal(err)
	}
	if registry.Devices[0].ID != "device-alpha" || registry.Devices[1].ID != "device-zeta" {
		t.Fatalf("allowed order tie was not sorted by ID: %#v", registry.Devices)
	}
}

func TestRegistryInvalidFixtures(t *testing.T) {
	names := []string{
		"registry-duplicate-device-id.json",
		"registry-invalid-device-id.json",
		"registry-bad-default.json",
		"registry-default-disabled.json",
		"registry-bad-fqdn.json",
		"registry-ip-as-fqdn.json",
		"registry-url-as-fqdn.json",
		"registry-unknown-field.json",
		"registry-17-devices.json",
		"registry-invalid-stale-offline.json",
		"registry-missing-ingestion.json",
		"registry-invalid-ingestion-mode.json",
		"registry-cutover-without-active.json",
		"registry-cutover-without-expiry.json",
		"registry-expired-cutover.json",
	}
	for _, name := range names {
		t.Run(name, func(t *testing.T) {
			if _, err := DecodeRegistry(fixture(t, "invalid", name), fixtureNow); err == nil {
				t.Fatal("invalid registry was accepted")
			}
		})
	}
}

func TestRegistryNormalizesFQDNAndDisplayName(t *testing.T) {
	data := fixture(t, "valid", "registry-single.json")
	data = []byte(strings.Replace(string(data), "alpha.example.invalid", "ALPHA.EXAMPLE.INVALID.", 1))
	registry, err := DecodeRegistry(data, fixtureNow)
	if err != nil {
		t.Fatal(err)
	}
	if got := *registry.Devices[0].ExpectedFQDN; got != "alpha.example.invalid" {
		t.Fatalf("FQDN was not normalized: %q", got)
	}
}

func TestVirtualRegistryRequiresExplicitScopeAndTargetAuthority(t *testing.T) {
	data := fixture(t, "valid", "registry-single.json")
	var raw map[string]any
	if err := json.Unmarshal(data, &raw); err != nil {
		t.Fatal(err)
	}
	devices := raw["devices"].([]any)
	device := devices[0].(map[string]any)
	device["client_type"] = "virtual"
	device["execution_location"] = "synthetic-runner"
	device["allowed_collectors"] = []string{"unifi"}
	device["configured_collectors"] = []string{"unifi"}
	device["allowed_sources"] = map[string]any{"unifi": []string{"remote_ssh"}}
	device["allowed_targets"] = map[string]any{"unifi": []string{"udw-test"}}
	encoded, err := json.Marshal(raw)
	if err != nil {
		t.Fatal(err)
	}
	registry, err := DecodeRegistry(encoded, fixtureNow)
	if err != nil {
		t.Fatal(err)
	}
	if got := registry.Devices[0].ClientType; got != "virtual" {
		t.Fatalf("registry client type = %q", got)
	}
	for name, mutate := range map[string]func(*RegistryDevice){
		"missing-execution-location":    func(value *RegistryDevice) { value.ExecutionLocation = "" },
		"missing-configured-collectors": func(value *RegistryDevice) { value.ConfiguredCollectors = nil },
		"wrong-collector":               func(value *RegistryDevice) { value.AllowedCollectors = []string{"unifi", "docker"} },
		"missing-target":                func(value *RegistryDevice) { value.AllowedTargets = nil },
		"legacy-ingestion": func(value *RegistryDevice) {
			value.Ingestion = IngestionOwnership{Mode: "legacy", ActiveProtocol: stringPointer("legacy_single_device")}
		},
	} {
		t.Run(name, func(t *testing.T) {
			candidate := *registry
			candidate.Devices = append([]RegistryDevice(nil), registry.Devices...)
			mutate(&candidate.Devices[0])
			if err := ValidateRegistry(&candidate, fixtureNow); err == nil {
				t.Fatal("invalid Virtual registry authority was accepted")
			}
		})
	}
}

func TestPhysicalRegistryMayDeclareConfiguredCollectors(t *testing.T) {
	registry, err := DecodeRegistry(fixture(t, "valid", "registry-single.json"), fixtureNow)
	if err != nil {
		t.Fatal(err)
	}
	registry.Devices[0].ConfiguredCollectors = []string{"hardware", "docker", "unifi"}
	if err := ValidateRegistry(registry, fixtureNow); err != nil {
		t.Fatalf("valid Physical configured collector list rejected: %v", err)
	}
	registry.Devices[0].ConfiguredCollectors = []string{"hardware", "unsupported"}
	if err := ValidateRegistry(registry, fixtureNow); err == nil {
		t.Fatal("unknown Physical collector was accepted")
	}
}

func TestVirtualEnvelopeMustMatchRegisteredCollectionAuthority(t *testing.T) {
	data := fixture(t, "valid", "registry-single.json")
	var raw map[string]any
	if err := json.Unmarshal(data, &raw); err != nil {
		t.Fatal(err)
	}
	device := raw["devices"].([]any)[0].(map[string]any)
	device["client_type"] = "virtual"
	device["execution_location"] = "synthetic-runner"
	device["allowed_collectors"] = []string{"unifi"}
	device["configured_collectors"] = []string{"unifi"}
	device["allowed_sources"] = map[string]any{"unifi": []string{"remote_ssh"}}
	device["allowed_targets"] = map[string]any{"unifi": []string{"udw-test"}}
	encoded, _ := json.Marshal(raw)
	registry, err := DecodeRegistry(encoded, fixtureNow)
	if err != nil {
		t.Fatal(err)
	}
	registered := registry.Devices[0]
	envelope := &DeviceUpdateEnvelope{
		SchemaVersion: 2,
		Device:        EnvelopeDevice{ID: registered.ID},
		CollectedAt:   "2026-12-06T00:00:00Z",
		CollectionContext: &CollectionContext{
			ClientType: "virtual", ExecutionLocation: "synthetic-runner",
			Collectors: map[string]CollectionSourceContext{"unifi": {TargetID: "udw-test", Sources: []string{"remote_ssh"}}},
		},
		Stats: map[string]json.RawMessage{
			"extension_version": json.RawMessage(`"1.0-draft"`),
			"unifi":             json.RawMessage(`{"collection_status":"available"}`),
		},
	}
	if err := ValidateDeviceUpdateEnvelope(envelope); err != nil {
		t.Fatalf("valid Virtual envelope rejected: %v", err)
	}
	if err := ValidateRegisteredCollectionContext(registered, envelope); err != nil {
		t.Fatalf("matching registered Virtual envelope rejected: %v", err)
	}
	mutations := map[string]func(*DeviceUpdateEnvelope){
		"wrong-location": func(value *DeviceUpdateEnvelope) { value.CollectionContext.ExecutionLocation = "other-runner" },
		"wrong-target": func(value *DeviceUpdateEnvelope) {
			item := value.CollectionContext.Collectors["unifi"]
			item.TargetID = "other-device"
			value.CollectionContext.Collectors["unifi"] = item
		},
		"wrong-source": func(value *DeviceUpdateEnvelope) {
			item := value.CollectionContext.Collectors["unifi"]
			item.Sources = []string{"remote_api"}
			value.CollectionContext.Collectors["unifi"] = item
		},
		"host-metric": func(value *DeviceUpdateEnvelope) { value.Stats["cpu"] = json.RawMessage(`50`) },
		"hostname":    func(value *DeviceUpdateEnvelope) { value.Device.Hostname = stringPointer("container-host") },
	}
	for name, mutate := range mutations {
		t.Run(name, func(t *testing.T) {
			candidate := *envelope
			context := *envelope.CollectionContext
			context.Collectors = map[string]CollectionSourceContext{}
			for key, value := range envelope.CollectionContext.Collectors {
				value.Sources = append([]string(nil), value.Sources...)
				context.Collectors[key] = value
			}
			candidate.CollectionContext = &context
			candidate.Device = envelope.Device
			candidate.Stats = map[string]json.RawMessage{}
			for key, value := range envelope.Stats {
				candidate.Stats[key] = append(json.RawMessage(nil), value...)
			}
			mutate(&candidate)
			if err := ValidateRegisteredCollectionContext(registered, &candidate); err == nil {
				t.Fatal("mismatched Virtual envelope was accepted")
			}
		})
	}
}

func TestRegistryNormalizesAndBoundsEasyTierExpectationCIDRs(t *testing.T) {
	data := fixture(t, "valid", "registry-v2-only.json")
	data = []byte(strings.Replace(
		string(data),
		`"ingestion": {`,
		`"easytier_expectation":{"administrative_role":"site_router","network_name":" synthetic-network ","overlay_ipv4":"10.250.250.1","proxy_cidrs":["192.168.68.1/24"]},"ingestion": {`,
		1,
	))
	registry, err := DecodeRegistry(data, fixtureNow)
	if err != nil {
		t.Fatal(err)
	}
	if got := registry.Devices[0].EasyTierExpectation.ProxyCIDRs; len(got) != 1 || got[0] != "192.168.68.0/24" {
		t.Fatalf("EasyTier expectation CIDR was not canonicalized: %#v", got)
	}
	if got := registry.Devices[0].EasyTierExpectation.NetworkName; got != "synthetic-network" {
		t.Fatalf("EasyTier expectation network name was not normalized: %q", got)
	}
	data = []byte(strings.Replace(string(data), "192.168.68.1/24", "10.0.0.1/0", 1))
	if _, err := DecodeRegistry(data, fixtureNow); err == nil {
		t.Fatal("EasyTier expectation accepted a prefix spanning public space")
	}
}

func TestCredentialContractAndValidityWindows(t *testing.T) {
	record, err := DecodeCredentialRecord(fixture(t, "valid", "credential-rotation.json"))
	if err != nil {
		t.Fatal(err)
	}
	active := ActiveCredentialIDs(*record, fixtureNow)
	if strings.Join(active, ",") != "current,next" {
		t.Fatalf("unexpected active slots: %v", active)
	}
	if active := ActiveCredentialIDs(*record, time.Date(2025, 1, 1, 0, 0, 0, 0, time.UTC)); len(active) != 0 {
		t.Fatalf("not-yet-valid credentials became active: %v", active)
	}
	if active := ActiveCredentialIDs(*record, time.Date(2100, 1, 1, 0, 0, 0, 0, time.UTC)); len(active) != 0 {
		t.Fatalf("expired credentials remained active: %v", active)
	}
	currentOnly := *record
	currentOnly.Credentials = append([]Credential(nil), record.Credentials[0])
	if err := ValidateCredentialRecord(&currentOnly); err != nil {
		t.Fatalf("valid current-only credential was rejected: %v", err)
	}
	for _, name := range []string{
		"credential-duplicate-slot.json",
		"credential-invalid-digest.json",
		"credential-excessive-count.json",
	} {
		t.Run(name, func(t *testing.T) {
			if _, err := DecodeCredentialRecord(fixture(t, "invalid", name)); err == nil {
				t.Fatal("invalid credential record was accepted")
			}
		})
	}
}

func TestLegacyMappingCrossFileValidation(t *testing.T) {
	registry, err := DecodeRegistry(fixture(t, "valid", "registry-legacy-only.json"), fixtureNow)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := DecodeLegacyMappings(
		fixture(t, "valid", "legacy-mapping.json"), registry, fixtureNow,
	); err != nil {
		t.Fatal(err)
	}
	for _, name := range []string{"legacy-duplicate-username.json", "legacy-duplicate-device.json"} {
		t.Run(name, func(t *testing.T) {
			if _, err := DecodeLegacyMappings(fixture(t, "invalid", name), registry, fixtureNow); err == nil {
				t.Fatal("invalid one-to-one mapping was accepted")
			}
		})
	}

	v2Registry, err := DecodeRegistry(fixture(t, "valid", "registry-v2-only.json"), fixtureNow)
	if err != nil {
		t.Fatal(err)
	}
	incompatible := []byte(`{"version":1,"mappings":[{"username":"synthetic-user","device_id":"v2-alpha"}]}`)
	if _, err := DecodeLegacyMappings(incompatible, v2Registry, fixtureNow); err == nil {
		t.Fatal("legacy mapping to device_v2 owner was accepted")
	}

	missing := []byte(`{"version":1,"mappings":[{"username":"synthetic-user","device_id":"missing-device"}]}`)
	if _, err := DecodeLegacyMappings(missing, registry, fixtureNow); err == nil {
		t.Fatal("legacy mapping to missing registry device was accepted")
	}

	disabled := *registry
	disabled.Devices = append([]RegistryDevice(nil), registry.Devices...)
	disabled.Devices[0].Enabled = boolPointer(false)
	if _, err := DecodeLegacyMappings(
		fixture(t, "valid", "legacy-mapping.json"), &disabled, fixtureNow,
	); err == nil {
		t.Fatal("legacy mapping to disabled registry device was accepted")
	}
}

func TestEnvelopeFixturesAndIdentityBinding(t *testing.T) {
	for _, name := range []string{"envelope-all-domains.json", "envelope-partial-domain-failure.json"} {
		t.Run(name, func(t *testing.T) {
			envelope, err := DecodeDeviceUpdateEnvelope(fixture(t, "valid", name))
			if err != nil {
				t.Fatal(err)
			}
			if err := ValidateEnvelopeIdentity(envelope.Device.ID, *envelope); err != nil {
				t.Fatal(err)
			}
		})
	}
	var mismatch struct {
		HeaderDeviceID string               `json:"header_device_id"`
		Body           DeviceUpdateEnvelope `json:"body"`
	}
	if err := json.Unmarshal(fixture(t, "invalid", "envelope-header-body-mismatch.json"), &mismatch); err != nil {
		t.Fatal(err)
	}
	if err := ValidateEnvelopeIdentity(mismatch.HeaderDeviceID, mismatch.Body); err == nil {
		t.Fatal("header/body mismatch was accepted")
	}
	for _, name := range []string{
		"envelope-unknown-field.json",
		"envelope-credential-in-body.json",
		"envelope-config-in-body.json",
		"envelope-command-in-body.json",
		"envelope-invalid-collected-at.json",
	} {
		t.Run(name, func(t *testing.T) {
			if _, err := DecodeDeviceUpdateEnvelope(fixture(t, "invalid", name)); err == nil {
				t.Fatal("invalid envelope was accepted")
			}
		})
	}
}

func TestEnvelopeRejectsIDFQDNTimeAndBodyLimit(t *testing.T) {
	base := fixture(t, "valid", "envelope-all-domains.json")
	for name, oldNew := range map[string][2]string{
		"id":   {`"device-alpha"`, `"INVALID ID"`},
		"fqdn": {`"alpha.example.invalid"`, `"192.0.2.10"`},
		"time": {`"2026-07-01T12:00:00Z"`, `"2026-07-01 12:00:00"`},
	} {
		t.Run(name, func(t *testing.T) {
			data := []byte(strings.Replace(string(base), oldNew[0], oldNew[1], 1))
			if _, err := DecodeDeviceUpdateEnvelope(data); err == nil {
				t.Fatal("invalid envelope value was accepted")
			}
		})
	}
	var descriptor struct {
		SyntheticSizeBytes int `json:"synthetic_size_bytes"`
	}
	if err := json.Unmarshal(
		fixture(t, "invalid", "envelope-oversized-descriptor.json"), &descriptor,
	); err != nil {
		t.Fatal(err)
	}
	oversized := make([]byte, descriptor.SyntheticSizeBytes)
	if _, err := DecodeDeviceUpdateEnvelope(oversized); err == nil {
		t.Fatal("oversized envelope was accepted")
	}
}

func TestResponseContracts(t *testing.T) {
	var success SuccessResponse
	if err := decodeStrict(fixture(t, "valid", "response-success.json"), &success); err != nil {
		t.Fatal(err)
	}
	if err := ValidateSuccessResponse(success); err != nil {
		t.Fatal(err)
	}
	var publicError ErrorResponse
	if err := decodeStrict(fixture(t, "valid", "response-error.json"), &publicError); err != nil {
		t.Fatal(err)
	}
	if err := ValidateErrorResponse(publicError); err != nil {
		t.Fatal(err)
	}
}
