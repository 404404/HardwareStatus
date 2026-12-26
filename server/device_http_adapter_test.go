package main

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"encoding/pem"
	"errors"
	"log"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"reflect"
	"sort"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/cppla/serverstatus/server/contracts"
)

func TestDeviceEndpointDefaultsDisabledAndMethodIsFixed(t *testing.T) {
	registry := testRegistry(
		testRegistryDevice("device-alpha", "Alpha", 10, true, "device_v2", nil),
	)
	app := newStageCApp(t, registry, []contracts.CredentialRecord{
		activeTestCredentialRecord("device-alpha"),
	}, func(opts *Options) {
		opts.DeviceEndpointEnabled = false
	})
	response := performDeviceUpdateRequest(
		app, http.MethodPost, validDeviceEnvelope(t, "device-alpha", nil, 12),
		testCurrentToken, "device-alpha", true,
	)
	if response.Code != http.StatusNotFound ||
		response.Header().Get("Cache-Control") != "no-store" {
		t.Fatalf("disabled endpoint was exposed: %d %#v", response.Code, response.Header())
	}
	commandRequest := httptest.NewRequest(
		http.MethodPost,
		"https://example.invalid"+deviceUpdatePath+"/command",
		nil,
	)
	commandResponse := httptest.NewRecorder()
	app.router().ServeHTTP(commandResponse, commandRequest)
	if commandResponse.Code != http.StatusNotFound {
		t.Fatalf("unexpected command/control route exists: %d", commandResponse.Code)
	}

	enabled := newStageCApp(t, registry, []contracts.CredentialRecord{
		activeTestCredentialRecord("device-alpha"),
	}, nil)
	response = performDeviceUpdateRequest(
		enabled, http.MethodGet, nil, testCurrentToken, "device-alpha", true,
	)
	if response.Code != http.StatusMethodNotAllowed ||
		response.Header().Get("Allow") != http.MethodPost {
		t.Fatalf("non-POST method was not rejected with Allow: POST: %d %#v",
			response.Code, response.Header())
	}
}

func TestDeviceEndpointAcceptsDirectTLSAndSanitizesSuccess(t *testing.T) {
	registry := testRegistry(
		testRegistryDevice("device-alpha", "Alpha", 10, true, "device_v2", nil),
	)
	app := newStageCApp(t, registry, []contracts.CredentialRecord{
		activeTestCredentialRecord("device-alpha"),
	}, nil)
	server := httptest.NewTLSServer(app.router())
	defer server.Close()
	request, err := http.NewRequest(
		http.MethodPost,
		server.URL+deviceUpdatePath,
		bytes.NewReader(validDeviceEnvelope(t, "device-alpha", nil, 42)),
	)
	if err != nil {
		t.Fatal(err)
	}
	setDeviceHeaders(request, testCurrentToken, "device-alpha")
	response, err := server.Client().Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusAccepted ||
		response.Header.Get("Cache-Control") != "no-store" ||
		!strings.HasPrefix(response.Header.Get("Content-Type"), "application/json") {
		t.Fatalf("direct TLS update failed: status=%d headers=%#v",
			response.StatusCode, response.Header)
	}
	var success contracts.SuccessResponse
	if err := json.NewDecoder(response.Body).Decode(&success); err != nil {
		t.Fatal(err)
	}
	if err := contracts.ValidateSuccessResponse(success); err != nil ||
		!success.Accepted || len(success.Monitors) != 1 ||
		success.Monitors[0].Name != "example" ||
		!strings.HasPrefix(success.ConfigGeneration, "g-") {
		t.Fatalf("success response is not sanitized/valid: %#v err=%v", success, err)
	}
	node := app.nodes["device-alpha"]
	if node.Stats.CPU != 42 || node.ProtocolMode != "device_v2" ||
		node.LastAcceptedGeneration == 0 {
		t.Fatalf("TLS adapter did not call unified ingestion: %#v", node)
	}
}

func TestPythonDeviceV2ClientToStageCAdapterEndToEnd(t *testing.T) {
	registry := testRegistry(
		testRegistryDevice("device-alpha", "Alpha", 10, true, "device_v2", nil),
		testRegistryDevice("device-beta", "Beta", 20, true, "device_v2", nil),
	)
	app := newStageCApp(t, registry, []contracts.CredentialRecord{
		activeTestCredentialRecord("device-alpha"),
		testCredentialRecord("device-beta", testCredentialSlot(
			"current", testNextToken, time.Now().Add(-time.Hour), time.Now().Add(time.Hour),
		)),
	}, nil)
	var logs bytes.Buffer
	app.logger = log.New(&logs, "", 0)
	server := httptest.NewTLSServer(app.router())
	defer server.Close()

	directory := t.TempDir()
	tokenPath := filepath.Join(directory, "device.token")
	if err := os.WriteFile(tokenPath, []byte(testCurrentToken), 0o600); err != nil {
		t.Fatal(err)
	}
	certificate := server.Certificate()
	caData := pem.EncodeToMemory(&pem.Block{
		Type: "CERTIFICATE", Bytes: certificate.Raw,
	})
	caPath := filepath.Join(directory, "local-ca.pem")
	if err := os.WriteFile(caPath, caData, 0o600); err != nil {
		t.Fatal(err)
	}
	workingDirectory, err := os.Getwd()
	if err != nil {
		t.Fatal(err)
	}
	repositoryRoot := filepath.Dir(workingDirectory)
	fixturePath := filepath.Join(
		repositoryRoot, "testdata", "migration", "update-normal.json",
	)
	python := `
import json
import os
import sys
import tempfile
import uuid
from datetime import datetime, timezone
sys.path.insert(0, sys.argv[1])
from multi_device_contracts import ClientV2Config, build_envelope
from device_client_transport import DeviceHTTPSClient
from easytier_collector import _empty_payload
from external_report_receiver import EasyTierReportReceiver
config = ClientV2Config(
    server_url=sys.argv[2],
    device_id="device-alpha",
    device_name="Synthetic Alpha",
    device_fqdn=None,
    token_file=sys.argv[3],
    ca_file=sys.argv[4],
    connect_timeout_seconds=5,
    read_timeout_seconds=5,
)
with open(sys.argv[5], "r", encoding="utf-8") as source:
    stats = json.load(source)
stats["cpu"] = 73
stats["lucky"]["source"] = "remote_api"
now = datetime.now(timezone.utc).replace(microsecond=0)
collected_at = now.isoformat().replace("+00:00", "Z")
reporter_data = _empty_payload("healthy")
reporter_data.update({
    "source": "easytier_cli", "updated_at": collected_at,
    "stale": False, "error": None,
})
reporter_data["node"]["state"] = "running"
reporter_data["connectors"].update({
    "total": 1, "displayed_total": 1, "truncated": False,
    "tcp_configured": True, "tcp_active": True,
    "items": [{"url": "tcp://127.0.0.1:11010", "endpoint": "127.0.0.1:11010",
               "transport": "tcp", "address_family": "ipv4", "port": 11010,
               "raw_status": 0, "status": "connected"}],
})
reporter_data["traffic"].update({
    "samples_total": 1, "samples_displayed": 1, "samples_truncated": False,
    "samples": [{"name": "connector_status", "value": 1,
                  "labels": {"method_name": "connector_list"}}],
})
with tempfile.TemporaryDirectory() as reporter_dir:
    reporter_token_path = os.path.join(reporter_dir, "reporter-token")
    with open(reporter_token_path, "w", encoding="ascii") as token_file:
        token_file.write("SYNTHETIC_RECEIVER_TOKEN_0123456789abcdef")
    os.chmod(reporter_token_path, 0o600)
    receiver = EasyTierReportReceiver({
        "site_id": "site-68", "source_id": "site-68-easytier", "stale_seconds": 180,
        "state_file": os.path.join(reporter_dir, "state", "easytier.json"),
        "reporter_token_file": reporter_token_path,
        "listen_host": "127.0.0.1", "listen_port": 19443,
        "certificate_file": "unused-test-cert", "private_key_file": "unused-test-key",
    }, clock=lambda: now.timestamp())
    report = {
        "schema_version": 1, "module": "easytier", "site_id": "site-68",
        "source_id": "site-68-easytier", "report_id": str(uuid.uuid4()),
        "collected_at": collected_at, "status": "healthy", "data": reporter_data,
    }
    receiver._accept(None, json.dumps(report, separators=(",", ":")).encode())
    stats["easytier"] = receiver.collect()
envelope = build_envelope(
    config,
    collected_at=datetime.now(timezone.utc).replace(
        microsecond=0
    ).isoformat().replace("+00:00", "Z"),
    hostname="synthetic-alpha",
    stats=stats,
)
response = DeviceHTTPSClient(config).send(envelope)
print(json.dumps({
    "accepted": response["accepted"],
    "generation": response["config_generation"],
    "monitor_count": len(response["monitors"]),
}, separators=(",", ":")))
`
	command := exec.Command(
		"python3", "-c", python,
		filepath.Join(repositoryRoot, "clients"),
		server.URL,
		tokenPath,
		caPath,
		fixturePath,
	)
	output, err := command.CombinedOutput()
	if err != nil {
		t.Fatalf("local Python→Go integration failed: %v output=%s", err, output)
	}
	var result struct {
		Accepted     bool   `json:"accepted"`
		Generation   string `json:"generation"`
		MonitorCount int    `json:"monitor_count"`
	}
	if err := json.Unmarshal(bytes.TrimSpace(output), &result); err != nil {
		t.Fatalf("invalid local integration output: %v output=%s", err, output)
	}
	if !result.Accepted || result.MonitorCount != 1 ||
		!strings.HasPrefix(result.Generation, "g-") {
		t.Fatalf("Python Client rejected sanitized Stage C response: %#v", result)
	}
	if app.nodes["device-alpha"].Stats.CPU != 73 ||
		app.nodes["device-beta"].HasUpdate {
		t.Fatalf("cross-language ingestion crossed device state: alpha=%#v beta=%#v",
			app.nodes["device-alpha"], app.nodes["device-beta"])
	}
	accepted := app.nodes["device-alpha"].Extension
	if accepted.EasyTier.Reporting == nil || accepted.EasyTier.Reporting.SourceID != "site-68-easytier" ||
		accepted.EasyTier.Reporting.LastAttemptStatus != "healthy" || len(accepted.EasyTier.Connectors.Items) != 1 ||
		accepted.EasyTier.Connectors.Items[0].RawStatus == nil || *accepted.EasyTier.Connectors.Items[0].RawStatus != 0 ||
		len(accepted.EasyTier.Traffic.Samples) != 1 ||
		accepted.EasyTier.Traffic.Samples[0].Labels["method_name"] != "connector_list" {
		t.Fatalf("Reporter projection did not survive end-to-end ingestion: %#v", accepted.EasyTier)
	}
	if accepted.Lucky.Source != LuckySourceRemoteAPI {
		t.Fatalf("remote Lucky source did not survive end-to-end ingestion: %q", accepted.Lucky.Source)
	}
	if strings.Contains(logs.String(), testCurrentToken) ||
		strings.Contains(logs.String(), "synthetic-alpha") {
		t.Fatalf("cross-language integration leaked secret identity data: %s", logs.String())
	}
}

func TestDeviceEndpointTransportAndTrustedProxyBoundaries(t *testing.T) {
	registry := testRegistry(
		testRegistryDevice("device-alpha", "Alpha", 10, true, "device_v2", nil),
	)
	credentials := []contracts.CredentialRecord{activeTestCredentialRecord("device-alpha")}
	plain := newStageCApp(t, registry, credentials, func(opts *Options) {
		opts.AllowLoopbackDeviceHTTP = false
	})
	for name, mutate := range map[string]func(*http.Request){
		"plain-http": func(*http.Request) {},
		"forged-forwarded-proto": func(request *http.Request) {
			request.Header.Set("X-Forwarded-Proto", "https")
		},
	} {
		t.Run(name, func(t *testing.T) {
			request := newDeviceRequest(
				http.MethodPost, validDeviceEnvelope(t, "device-alpha", nil, 12),
				testCurrentToken, "device-alpha", false,
			)
			mutate(request)
			request.RemoteAddr = "127.0.0.1:40000"
			response := httptest.NewRecorder()
			plain.router().ServeHTTP(response, request)
			if response.Code != http.StatusForbidden {
				t.Fatalf("insecure request was accepted: %d", response.Code)
			}
		})
	}

	loopbackTest := newStageCApp(t, registry, credentials, func(opts *Options) {
		opts.AllowLoopbackDeviceHTTP = true
	})
	response := performDeviceUpdateRequest(
		loopbackTest, http.MethodPost,
		validDeviceEnvelope(t, "device-alpha", nil, 13),
		testCurrentToken, "device-alpha", false,
	)
	if response.Code != http.StatusAccepted {
		t.Fatalf("explicit loopback test mode was rejected: %d %s", response.Code, response.Body.String())
	}
	nonLoopback := newDeviceRequest(
		http.MethodPost, validDeviceEnvelope(t, "device-alpha", nil, 14),
		testCurrentToken, "device-alpha", false,
	)
	nonLoopback.RemoteAddr = "192.0.2.10:40000"
	recorder := httptest.NewRecorder()
	loopbackTest.router().ServeHTTP(recorder, nonLoopback)
	if recorder.Code != http.StatusForbidden {
		t.Fatalf("non-loopback HTTP entered test mode: %d", recorder.Code)
	}

	trusted := newStageCApp(t, registry, credentials, func(opts *Options) {
		opts.AllowLoopbackDeviceHTTP = false
		opts.TrustedProxyMode = true
		opts.TrustedProxyCIDRs = "192.0.2.10/32"
	})
	for _, testCase := range []struct {
		name       string
		remoteAddr string
		proto      []string
		want       int
	}{
		{"trusted", "192.0.2.10:443", []string{"https"}, http.StatusAccepted},
		{"untrusted", "192.0.2.11:443", []string{"https"}, http.StatusForbidden},
		{"invalid-proto", "192.0.2.10:443", []string{"http"}, http.StatusForbidden},
		{"multiple-proto", "192.0.2.10:443", []string{"https", "https"}, http.StatusForbidden},
	} {
		t.Run(testCase.name, func(t *testing.T) {
			request := newDeviceRequest(
				http.MethodPost, validDeviceEnvelope(t, "device-alpha", nil, 15),
				testCurrentToken, "device-alpha", false,
			)
			request.RemoteAddr = testCase.remoteAddr
			request.Header["X-Forwarded-Proto"] = testCase.proto
			response := httptest.NewRecorder()
			trusted.router().ServeHTTP(response, request)
			if response.Code != testCase.want {
				t.Fatalf("proxy boundary status=%d want=%d body=%s",
					response.Code, testCase.want, response.Body.String())
			}
		})
	}
}

func TestDeviceEndpointAcceptsLegacyCarrierProbeFieldsWithoutProjection(t *testing.T) {
	registry := testRegistry(
		testRegistryDevice("device-alpha", "Alpha", 10, true, "device_v2", nil),
	)
	app := newStageCApp(t, registry, []contracts.CredentialRecord{
		activeTestCredentialRecord("device-alpha"),
	}, nil)
	body := validDeviceEnvelope(t, "device-alpha", nil, 12)
	for key, value := range map[string]any{
		"ping_10010": 1.0, "ping_189": 2.0, "ping_10086": 3.0,
		"time_10010": 10, "time_189": 20, "time_10086": 30,
	} {
		body = replaceStatsEnvelopeField(t, body, key, value)
	}
	response := performDeviceUpdateRequest(
		app, http.MethodPost, body, testCurrentToken, "device-alpha", true,
	)
	if response.Code != http.StatusAccepted {
		t.Fatalf("legacy 2.3 carrier fields rejected: status=%d body=%s", response.Code, response.Body.String())
	}
	node := app.nodes["device-alpha"]
	if node.ProtocolMode != "device_v2" || node.Stats.CPU != 12 {
		t.Fatalf("legacy update did not preserve retained telemetry: %#v", node)
	}
	servers, ok := app.snapshotStats(false)["servers"].([]any)
	if !ok || len(servers) != 1 {
		t.Fatalf("unexpected stats projection: %#v", servers)
	}
	server, ok := servers[0].(map[string]any)
	if !ok {
		t.Fatalf("unexpected server projection: %#v", servers[0])
	}
	for _, key := range []string{"ping_10010", "ping_189", "ping_10086", "time_10010", "time_189", "time_10086"} {
		if _, exists := server[key]; exists {
			t.Fatalf("legacy carrier field was projected: %s", key)
		}
	}
}

func TestDeviceEndpointHTTPValidationMatrix(t *testing.T) {
	registry := testRegistry(
		testRegistryDevice("device-alpha", "Alpha", 10, true, "device_v2", nil),
	)
	app := newStageCApp(t, registry, []contracts.CredentialRecord{
		activeTestCredentialRecord("device-alpha"),
	}, nil)
	validBody := validDeviceEnvelope(t, "device-alpha", nil, 12)
	invalidCollectedAt := replaceEnvelopeField(
		t, validBody, "collected_at", "not-a-timestamp",
	)
	futureCollectedAt := replaceEnvelopeField(
		t, validBody, "collected_at",
		time.Now().UTC().Add(MaxDeviceClockSkew+time.Minute).Format(time.RFC3339),
	)
	unknownDeviceField := addDeviceEnvelopeField(
		t, validBody, "unexpected", "raw-secret-marker",
	)
	missingRequiredStats := removeStatsEnvelopeField(t, validBody, "hardware")
	tests := []struct {
		name   string
		body   []byte
		token  string
		device string
		mutate func(*http.Request)
		want   int
	}{
		{"unsupported-content-type", validBody, testCurrentToken, "device-alpha", func(request *http.Request) {
			request.Header.Set("Content-Type", "text/plain")
		}, http.StatusUnsupportedMediaType},
		{"valid-charset", validBody, testCurrentToken, "device-alpha", func(request *http.Request) {
			request.Header.Set("Content-Type", "application/json; charset=UTF-8")
		}, http.StatusAccepted},
		{"invalid-charset", validBody, testCurrentToken, "device-alpha", func(request *http.Request) {
			request.Header.Set("Content-Type", "application/json; charset=latin1")
		}, http.StatusUnsupportedMediaType},
		{"empty-body", nil, testCurrentToken, "device-alpha", nil, http.StatusBadRequest},
		{"trailing-json", append(append([]byte(nil), validBody...), []byte(` {}`)...), testCurrentToken, "device-alpha", nil, http.StatusBadRequest},
		{"unknown-field", addEnvelopeField(t, validBody, "raw-secret-marker", true), testCurrentToken, "device-alpha", nil, http.StatusBadRequest},
		{"unknown-device-field", unknownDeviceField, testCurrentToken, "device-alpha", nil, http.StatusBadRequest},
		{"missing-required-stats", missingRequiredStats, testCurrentToken, "device-alpha", nil, http.StatusBadRequest},
		{"invalid-collected-at", invalidCollectedAt, testCurrentToken, "device-alpha", nil, http.StatusBadRequest},
		{"future-collected-at", futureCollectedAt, testCurrentToken, "device-alpha", nil, http.StatusBadRequest},
		{"invalid-device-header", validBody, testCurrentToken, "INVALID ID", nil, http.StatusBadRequest},
		{"ip-device-header", validBody, testCurrentToken, "192.0.2.10", nil, http.StatusBadRequest},
		{"missing-device-header", validBody, testCurrentToken, "", nil, http.StatusBadRequest},
		{"duplicate-device-header", validBody, testCurrentToken, "device-alpha", func(request *http.Request) {
			request.Header["X-HermesStatus-Device-ID"] = []string{"device-alpha", "device-alpha"}
		}, http.StatusBadRequest},
		{"next-token", validBody, testNextToken, "device-alpha", nil, http.StatusAccepted},
		{"missing-token", validBody, "", "device-alpha", nil, http.StatusUnauthorized},
		{"wrong-token", validBody, testWrongToken, "device-alpha", nil, http.StatusUnauthorized},
		{"wrong-scheme", validBody, testCurrentToken, "device-alpha", func(request *http.Request) {
			request.Header.Set("Authorization", "Basic "+testCurrentToken)
		}, http.StatusUnauthorized},
		{"duplicate-authorization", validBody, testCurrentToken, "device-alpha", func(request *http.Request) {
			request.Header["Authorization"] = []string{"Bearer " + testCurrentToken, "Bearer " + testCurrentToken}
		}, http.StatusUnauthorized},
		{"unknown-device", validBody, testCurrentToken, "unknown-device", nil, http.StatusUnauthorized},
	}
	for _, testCase := range tests {
		t.Run(testCase.name, func(t *testing.T) {
			request := newDeviceRequest(
				http.MethodPost, testCase.body,
				testCase.token, testCase.device, true,
			)
			if testCase.mutate != nil {
				testCase.mutate(request)
			}
			response := httptest.NewRecorder()
			app.router().ServeHTTP(response, request)
			if response.Code != testCase.want {
				t.Fatalf("status=%d want=%d body=%s",
					response.Code, testCase.want, response.Body.String())
			}
			if response.Header().Get("Cache-Control") != "no-store" {
				t.Fatal("response omitted Cache-Control: no-store")
			}
			if testCase.want != http.StatusAccepted {
				assertBoundedDeviceError(t, response)
			}
		})
	}

	oversized := bytes.Repeat([]byte("x"), contracts.MaxEnvelopeBytes+1)
	response := performDeviceUpdateRequest(
		app, http.MethodPost, oversized, testCurrentToken, "device-alpha", true,
	)
	if response.Code != http.StatusRequestEntityTooLarge {
		t.Fatalf("oversized body status=%d body=%s", response.Code, response.Body.String())
	}
}

func TestUnknownAndMissingCredentialUseGenericPublicAuthenticationFailure(t *testing.T) {
	registry := testRegistry(
		testRegistryDevice("device-alpha", "Alpha", 10, true, "device_v2", nil),
		testRegistryDevice("device-missing", "Missing", 20, false, "device_v2", nil),
	)
	app := newStageCApp(t, registry, []contracts.CredentialRecord{
		activeTestCredentialRecord("device-alpha"),
	}, nil)
	var logs bytes.Buffer
	app.logger = log.New(&logs, "", 0)
	body := validDeviceEnvelope(t, "device-alpha", nil, 12)
	for _, testCase := range []struct {
		name     string
		deviceID string
		token    string
	}{
		{"unknown-device", "device-unknown", testCurrentToken},
		{"missing-credential", "device-missing", testCurrentToken},
		{"bad-token", "device-alpha", testWrongToken},
	} {
		t.Run(testCase.name, func(t *testing.T) {
			response := performDeviceUpdateRequest(
				app, http.MethodPost, body, testCase.token, testCase.deviceID, true,
			)
			if response.Code != http.StatusUnauthorized {
				t.Fatalf("public authentication status=%d body=%s",
					response.Code, response.Body.String())
			}
			var public contracts.ErrorResponse
			if err := json.Unmarshal(response.Body.Bytes(), &public); err != nil ||
				public.Error.Code != "unauthorized" ||
				!strings.HasPrefix(public.Error.RequestID, "req-") {
				t.Fatalf("authentication response exposed membership: %#v err=%v",
					public, err)
			}
		})
	}
	for _, forbidden := range []string{
		"device-alpha", "device-missing", "device-unknown",
		testCurrentToken, testWrongToken,
	} {
		if strings.Contains(logs.String(), forbidden) {
			t.Fatalf("authentication audit log leaked identity or secret %q: %s",
				forbidden, logs.String())
		}
	}
	for _, deviceID := range []string{"device-alpha", "device-missing"} {
		node := app.nodes[deviceID]
		if node.HasUpdate || node.LastAcceptedGeneration != 0 || !node.LastSeen.IsZero() {
			t.Fatalf("authentication failure modified %s: %#v", deviceID, node)
		}
	}
}

func TestDeviceEndpointIdentityOwnershipAndStateIsolation(t *testing.T) {
	expected := "alpha.example.invalid"
	registry := testRegistry(
		testRegistryDevice("device-alpha", "Alpha", 10, true, "device_v2", &expected),
		testRegistryDevice("device-beta", "Beta", 20, true, "device_v2", nil),
		testRegistryDevice("device-disabled", "Disabled", 30, false, "device_v2", nil),
		testRegistryDevice("device-legacy", "Legacy", 40, true, "legacy", nil),
	)
	registry.Defaults.DefaultDeviceID = "device-alpha"
	records := []contracts.CredentialRecord{
		activeTestCredentialRecord("device-alpha"),
		testCredentialRecord("device-beta", testCredentialSlot(
			"current", testNextToken, time.Now().Add(-time.Hour), time.Now().Add(time.Hour),
		)),
		testCredentialRecord("device-disabled", testCredentialSlot(
			"current", testWrongToken, time.Now().Add(-time.Hour), time.Now().Add(time.Hour),
		)),
		testCredentialRecord("device-legacy", testCredentialSlot(
			"current", testLegacyToken, time.Now().Add(-time.Hour), time.Now().Add(time.Hour),
		)),
	}
	app := newStageCApp(t, registry, records, nil)

	baseCollectedAt := time.Now().UTC().Truncate(time.Second)
	for index, testCase := range []struct {
		name     string
		headerID string
		bodyID   string
		token    string
		fqdn     *string
		want     int
	}{
		{"fqdn-match", "device-alpha", "device-alpha", testCurrentToken, &expected, http.StatusAccepted},
		{"header-body-mismatch", "device-alpha", "device-beta", testCurrentToken, nil, http.StatusForbidden},
		{"fqdn-missing", "device-alpha", "device-alpha", testCurrentToken, nil, http.StatusForbidden},
		{"fqdn-mismatch", "device-alpha", "device-alpha", testCurrentToken, stringPointer("other.example.invalid"), http.StatusForbidden},
		{"disabled", "device-disabled", "device-disabled", testWrongToken, nil, http.StatusForbidden},
		{"legacy-owner", "device-legacy", "device-legacy", testLegacyToken, nil, http.StatusForbidden},
		{"no-fqdn-expectation", "device-beta", "device-beta", testNextToken, nil, http.StatusAccepted},
	} {
		t.Run(testCase.name, func(t *testing.T) {
			beforeAlpha := app.nodes["device-alpha"].LastAcceptedGeneration
			beforeBeta := app.nodes["device-beta"].LastAcceptedGeneration
			body := replaceEnvelopeField(
				t,
				validDeviceEnvelope(t, testCase.bodyID, testCase.fqdn, 27),
				"collected_at",
				baseCollectedAt.Add(time.Duration(index)*time.Second).Format(time.RFC3339),
			)
			response := performDeviceUpdateRequest(
				app, http.MethodPost,
				body,
				testCase.token, testCase.headerID, true,
			)
			if response.Code != testCase.want {
				t.Fatalf("status=%d want=%d body=%s",
					response.Code, testCase.want, response.Body.String())
			}
			if testCase.want != http.StatusAccepted {
				if testCase.name == "fqdn-missing" || testCase.name == "fqdn-mismatch" {
					if app.nodes["device-alpha"].Stats.CPU != 27 ||
						app.nodes["device-alpha"].LastAcceptedGeneration != beforeAlpha {
						t.Fatal("FQDN failure replaced business data or generation")
					}
				} else if app.nodes["device-alpha"].LastAcceptedGeneration != beforeAlpha ||
					app.nodes["device-beta"].LastAcceptedGeneration != beforeBeta {
					t.Fatal("rejected identity/ownership request changed another device")
				}
			}
		})
	}

	invalidFQDN := stringPointer("192.0.2.10")
	response := performDeviceUpdateRequest(
		app, http.MethodPost,
		validDeviceEnvelope(t, "device-alpha", invalidFQDN, 99),
		testCurrentToken, "device-alpha", true,
	)
	if response.Code != http.StatusBadRequest ||
		app.nodes["device-alpha"].Stats.CPU == 99 {
		t.Fatalf("invalid FQDN was not rejected safely: %d", response.Code)
	}
}

func TestDeviceEndpointMalformedDomainDegradesOnlyAfterValidAuthentication(t *testing.T) {
	registry := testRegistry(
		testRegistryDevice("device-alpha", "Alpha", 10, true, "device_v2", nil),
	)
	app := newStageCApp(t, registry, []contracts.CredentialRecord{
		activeTestCredentialRecord("device-alpha"),
	}, nil)
	body := validDeviceEnvelope(t, "device-alpha", nil, 61)
	var envelope map[string]any
	_ = json.Unmarshal(body, &envelope)
	stats := envelope["stats"].(map[string]any)
	hardware := stats["hardware"].(map[string]any)
	hardware["unexpected_domain_field"] = "raw-secret-marker"
	body, _ = json.Marshal(envelope)

	response := performDeviceUpdateRequest(
		app, http.MethodPost, body, testWrongToken, "device-alpha", true,
	)
	if response.Code != http.StatusUnauthorized || app.nodes["device-alpha"].HasUpdate {
		t.Fatal("malformed domain reached state before authentication")
	}
	response = performDeviceUpdateRequest(
		app, http.MethodPost, body, testCurrentToken, "device-alpha", true,
	)
	if response.Code != http.StatusAccepted ||
		app.nodes["device-alpha"].Stats.CPU != 61 ||
		app.deviceStatusAt(app.nodes["device-alpha"], time.Now()) != "degraded" {
		t.Fatalf("authenticated partial domain was not isolated: %d %#v",
			response.Code, app.nodes["device-alpha"])
	}
}

func TestDeviceEndpointConcurrentDevicesRemainIsolated(t *testing.T) {
	registry := testRegistry(
		testRegistryDevice("device-alpha", "Alpha", 10, true, "device_v2", nil),
		testRegistryDevice("device-beta", "Beta", 20, true, "device_v2", nil),
	)
	app := newStageCApp(t, registry, []contracts.CredentialRecord{
		activeTestCredentialRecord("device-alpha"),
		testCredentialRecord("device-beta", testCredentialSlot(
			"current", testNextToken, time.Now().Add(-time.Hour), time.Now().Add(time.Hour),
		)),
	}, nil)
	type update struct {
		device string
		token  string
		body   []byte
	}
	updates := []update{
		{
			device: "device-alpha", token: testCurrentToken,
			body: validDeviceEnvelope(t, "device-alpha", nil, 31),
		},
		{
			device: "device-beta", token: testNextToken,
			body: validDeviceEnvelope(t, "device-beta", nil, 47),
		},
	}
	start := make(chan struct{})
	results := make(chan int, len(updates))
	var wait sync.WaitGroup
	for _, item := range updates {
		item := item
		wait.Add(1)
		go func() {
			defer wait.Done()
			<-start
			response := performDeviceUpdateRequest(
				app, http.MethodPost, item.body,
				item.token, item.device, true,
			)
			results <- response.Code
		}()
	}
	close(start)
	wait.Wait()
	close(results)
	for status := range results {
		if status != http.StatusAccepted {
			t.Fatalf("concurrent device update failed: %d", status)
		}
	}
	if app.nodes["device-alpha"].Stats.CPU != 31 ||
		app.nodes["device-beta"].Stats.CPU != 47 {
		t.Fatalf("concurrent updates crossed device state: alpha=%v beta=%v",
			app.nodes["device-alpha"].Stats.CPU, app.nodes["device-beta"].Stats.CPU)
	}
}

func TestDeviceEndpointErrorsAndLogsNeverExposeSecrets(t *testing.T) {
	registry := testRegistry(
		testRegistryDevice("device-alpha", "Alpha", 10, true, "device_v2", stringPointer("alpha.example.invalid")),
	)
	app := newStageCApp(t, registry, []contracts.CredentialRecord{
		activeTestCredentialRecord("device-alpha"),
	}, nil)
	var logs bytes.Buffer
	app.logger = log.New(&logs, "", 0)
	body := addEnvelopeField(
		t, validDeviceEnvelope(t, "device-alpha", nil, 12),
		"raw-secret-marker", "body-secret-marker",
	)
	snapshotTime := time.Unix(1_800_000_000, 0).UTC()
	beforeSnapshot, err := app.snapshotPersistenceV2(snapshotTime)
	if err != nil {
		t.Fatal(err)
	}
	beforePersistence, _ := json.Marshal(beforeSnapshot)
	wrongDigest := sha256.Sum256([]byte(testSecretToken))
	response := performDeviceUpdateRequest(
		app, http.MethodPost, body,
		testSecretToken, "device-alpha", true,
	)
	if response.Code != http.StatusUnauthorized {
		t.Fatalf("wrong credential status=%d", response.Code)
	}
	afterSnapshot, err := app.snapshotPersistenceV2(snapshotTime)
	if err != nil {
		t.Fatal(err)
	}
	afterPersistence, _ := json.Marshal(afterSnapshot)
	if !bytes.Equal(beforePersistence, afterPersistence) {
		t.Fatal("failed authentication changed persistence state")
	}
	statsJSON, _ := json.Marshal(app.SnapshotStats())
	combined := logs.String() + response.Body.String() + string(statsJSON)
	for _, forbidden := range []string{
		testSecretToken, "body-secret-marker", "raw-secret-marker",
		"alpha.example.invalid", "Authorization", "sha256",
		hex.EncodeToString(wrongDigest[:]), filepath.Dir(app.opts.DeviceCredentialsDir),
	} {
		if forbidden != "" && strings.Contains(combined, forbidden) {
			t.Fatalf("secret-bearing value %q leaked: %s", forbidden, combined)
		}
	}
	if strings.Contains(response.Body.String(), "current") ||
		strings.Contains(response.Body.String(), "next") {
		t.Fatalf("credential slot leaked in public error: %s", response.Body.String())
	}
}

func TestDeviceEndpointValidatesMonitorSnapshotBeforeIngestion(t *testing.T) {
	registry := testRegistry(
		testRegistryDevice("device-alpha", "Alpha", 10, true, "device_v2", nil),
	)
	app := newStageCApp(t, registry, []contracts.CredentialRecord{
		activeTestCredentialRecord("device-alpha"),
	}, nil)
	beforeGeneration := app.generation.Load()
	beforeUpdateID := app.updateID.Load()
	select {
	case <-app.statsWake:
	default:
	}
	beforeNode := *app.nodes["device-alpha"]
	beforeSnapshot, err := app.snapshotPersistenceV2(time.Unix(1_800_000_000, 0).UTC())
	if err != nil {
		t.Fatal(err)
	}
	app.configMu.Lock()
	app.runtime.Monitors = []MonitorConfig{{
		Name: "unsafe", Host: "https://example.invalid/?token=raw-secret-marker",
		Interval: 60, Type: "https",
	}}
	app.configMu.Unlock()
	response := performDeviceUpdateRequest(
		app, http.MethodPost, validDeviceEnvelope(t, "device-alpha", nil, 77),
		testCurrentToken, "device-alpha", true,
	)
	afterSnapshot, err := app.snapshotPersistenceV2(time.Unix(1_800_000_000, 0).UTC())
	if err != nil {
		t.Fatal(err)
	}
	if response.Code != http.StatusInternalServerError ||
		app.nodes["device-alpha"].HasUpdate != beforeNode.HasUpdate ||
		!app.nodes["device-alpha"].LastSeen.Equal(beforeNode.LastSeen) ||
		app.nodes["device-alpha"].LastAcceptedGeneration != beforeNode.LastAcceptedGeneration ||
		app.generation.Load() != beforeGeneration ||
		app.updateID.Load() != beforeUpdateID ||
		len(app.statsWake) != 0 ||
		!reflect.DeepEqual(beforeSnapshot, afterSnapshot) ||
		strings.Contains(response.Body.String(), "raw-secret-marker") {
		t.Fatalf("unsafe monitor boundary failed: %d %s", response.Code, response.Body.String())
	}
}

func TestDeviceEndpointFailsBeforeMutationWhenPersistencePreflightFails(t *testing.T) {
	registry := testRegistry(
		testRegistryDevice("device-alpha", "Alpha", 10, true, "device_v2", nil),
	)
	app := newStageCApp(t, registry, []contracts.CredentialRecord{
		activeTestCredentialRecord("device-alpha"),
	}, nil)
	if err := app.PersistStats(); err != nil {
		t.Fatal(err)
	}
	if err := app.PersistStats(); err != nil {
		t.Fatal(err)
	}
	if err := os.Remove(app.opts.PersistencePath + "~"); err != nil {
		t.Fatal(err)
	}
	target := filepath.Join(filepath.Dir(app.opts.PersistencePath), "unsafe-backup-target")
	targetBefore := []byte("must-not-change")
	if err := os.WriteFile(target, targetBefore, 0o600); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(target, app.opts.PersistencePath+"~"); err != nil {
		t.Fatal(err)
	}
	beforeNode := *app.nodes["device-alpha"]
	beforeUpdateID := app.updateID.Load()
	beforeGeneration := app.generation.Load()
	beforePrimary, err := os.ReadFile(app.opts.PersistencePath)
	if err != nil {
		t.Fatal(err)
	}
	response := performDeviceUpdateRequest(
		app,
		http.MethodPost,
		validDeviceEnvelope(t, "device-alpha", nil, 77),
		testCurrentToken,
		"device-alpha",
		true,
	)
	afterPrimary, err := os.ReadFile(app.opts.PersistencePath)
	if err != nil {
		t.Fatal(err)
	}
	targetAfter, err := os.ReadFile(target)
	if err != nil {
		t.Fatal(err)
	}
	afterNode := app.nodes["device-alpha"]
	if response.Code != http.StatusInternalServerError ||
		afterNode.HasUpdate != beforeNode.HasUpdate ||
		afterNode.LastAcceptedGeneration != beforeNode.LastAcceptedGeneration ||
		!afterNode.LastSeen.Equal(beforeNode.LastSeen) ||
		app.updateID.Load() != beforeUpdateID ||
		app.generation.Load() != beforeGeneration ||
		!bytes.Equal(beforePrimary, afterPrimary) ||
		!bytes.Equal(targetBefore, targetAfter) {
		t.Fatalf(
			"failed persistence boundary mutated state: status=%d body=%s",
			response.Code,
			response.Body.String(),
		)
	}
}

func TestDeviceEndpointFailsWhenPrimaryIsReplacedAfterStartup(t *testing.T) {
	registry := testRegistry(
		testRegistryDevice("device-alpha", "Alpha", 10, true, "device_v2", nil),
	)
	app := newStageCApp(t, registry, []contracts.CredentialRecord{
		activeTestCredentialRecord("device-alpha"),
	}, nil)
	if err := app.PersistStats(); err != nil {
		t.Fatal(err)
	}
	if err := app.PersistStats(); err != nil {
		t.Fatal(err)
	}
	if err := os.Remove(app.opts.PersistencePath); err != nil {
		t.Fatal(err)
	}
	target := filepath.Join(filepath.Dir(app.opts.PersistencePath), "unsafe-primary-target")
	targetBefore := []byte("must-not-change")
	if err := os.WriteFile(target, targetBefore, 0o600); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(target, app.opts.PersistencePath); err != nil {
		t.Fatal(err)
	}
	beforeNode := *app.nodes["device-alpha"]
	beforeUpdateID := app.updateID.Load()
	beforeGeneration := app.generation.Load()
	beforeBackup, err := os.ReadFile(app.opts.PersistencePath + "~")
	if err != nil {
		t.Fatal(err)
	}
	response := performDeviceUpdateRequest(
		app,
		http.MethodPost,
		validDeviceEnvelope(t, "device-alpha", nil, 77),
		testCurrentToken,
		"device-alpha",
		true,
	)
	afterBackup, err := os.ReadFile(app.opts.PersistencePath + "~")
	if err != nil {
		t.Fatal(err)
	}
	targetAfter, err := os.ReadFile(target)
	if err != nil {
		t.Fatal(err)
	}
	afterNode := app.nodes["device-alpha"]
	if response.Code != http.StatusInternalServerError ||
		afterNode.HasUpdate != beforeNode.HasUpdate ||
		afterNode.LastAcceptedGeneration != beforeNode.LastAcceptedGeneration ||
		!afterNode.LastSeen.Equal(beforeNode.LastSeen) ||
		app.updateID.Load() != beforeUpdateID ||
		app.generation.Load() != beforeGeneration ||
		!bytes.Equal(beforeBackup, afterBackup) ||
		!bytes.Equal(targetBefore, targetAfter) {
		t.Fatalf(
			"replaced primary boundary mutated state: status=%d body=%s",
			response.Code,
			response.Body.String(),
		)
	}
}

func TestDeviceEndpointRejectsStaleConflictAndAcceptsIdempotentReplay(t *testing.T) {
	registry := testRegistry(
		testRegistryDevice("device-alpha", "Alpha", 10, true, "device_v2", nil),
	)
	app := newStageCApp(t, registry, []contracts.CredentialRecord{
		activeTestCredentialRecord("device-alpha"),
	}, nil)
	var logs bytes.Buffer
	app.logger = log.New(&logs, "", 0)
	collectedAt := time.Now().UTC().Truncate(time.Second)
	first := replaceEnvelopeField(
		t, validDeviceEnvelope(t, "device-alpha", nil, 31),
		"collected_at", collectedAt.Format(time.RFC3339),
	)
	if response := performDeviceUpdateRequest(
		app, http.MethodPost, first, testCurrentToken, "device-alpha", true,
	); response.Code != http.StatusAccepted {
		t.Fatalf("first report failed: %d %s", response.Code, response.Body.String())
	}
	node := app.nodes["device-alpha"]
	acceptedGeneration := node.LastAcceptedGeneration
	acceptedLastSeen := node.LastSeen
	before, err := app.snapshotPersistenceV2(time.Unix(1_800_000_000, 0).UTC())
	if err != nil {
		t.Fatal(err)
	}
	if response := performDeviceUpdateRequest(
		app, http.MethodPost, first, testCurrentToken, "device-alpha", true,
	); response.Code != http.StatusAccepted {
		t.Fatalf("identical replay was not idempotent: %d %s", response.Code, response.Body.String())
	}
	after, err := app.snapshotPersistenceV2(time.Unix(1_800_000_000, 0).UTC())
	if err != nil {
		t.Fatal(err)
	}
	if node.LastAcceptedGeneration != acceptedGeneration ||
		!node.LastSeen.Equal(acceptedLastSeen) ||
		!reflect.DeepEqual(before, after) {
		t.Fatal("idempotent replay mutated device or persistence state")
	}

	conflict := replaceEnvelopeField(
		t, validDeviceEnvelope(t, "device-alpha", nil, 99),
		"collected_at", collectedAt.Format(time.RFC3339),
	)
	response := performDeviceUpdateRequest(
		app, http.MethodPost, conflict, testCurrentToken, "device-alpha", true,
	)
	if response.Code != http.StatusConflict ||
		!strings.Contains(response.Body.String(), `"report_conflict"`) {
		t.Fatalf("same-time conflict was not rejected safely: %d %s", response.Code, response.Body.String())
	}
	stale := replaceEnvelopeField(
		t, validDeviceEnvelope(t, "device-alpha", nil, 88),
		"collected_at", collectedAt.Add(-time.Second).Format(time.RFC3339),
	)
	response = performDeviceUpdateRequest(
		app, http.MethodPost, stale, testCurrentToken, "device-alpha", true,
	)
	if response.Code != http.StatusConflict ||
		!strings.Contains(response.Body.String(), `"stale_report"`) ||
		node.Stats.CPU != 31 ||
		node.LastAcceptedGeneration != acceptedGeneration ||
		!node.LastSeen.Equal(acceptedLastSeen) {
		t.Fatalf("stale report changed accepted state: %d %s", response.Code, response.Body.String())
	}
	digest := sha256.Sum256(first)
	publicStats, err := json.Marshal(app.SnapshotStats())
	if err != nil {
		t.Fatal(err)
	}
	for _, public := range []string{
		string(publicStats), logs.String(), response.Body.String(),
	} {
		if strings.Contains(public, "last_request_digest") ||
			strings.Contains(public, hex.EncodeToString(digest[:])) {
			t.Fatal("request digest escaped persistence-only state")
		}
	}
}

func TestDeviceUpdateDecisionReplayPrecedesIdentity(t *testing.T) {
	expected := "alpha.example.invalid"
	mismatch := "other.example.invalid"
	activeProtocol := "device_v2"
	collectedAt := time.Now().UTC().Truncate(time.Second)
	acceptedDigest := sha256.Sum256([]byte("accepted"))
	node := &NodeState{
		Enabled:      true,
		ExpectedFQDN: &expected,
		Ownership: contracts.IngestionOwnership{
			Mode: "device_v2", ActiveProtocol: &activeProtocol,
		},
		CollectedAt:          collectedAt,
		LastRequestDigest:    acceptedDigest,
		HasLastRequestDigest: true,
	}
	app := &App{registry: &contracts.DeviceRegistry{}}
	for _, testCase := range []struct {
		name       string
		collected  time.Time
		digest     [32]byte
		wantReplay deviceReplayClass
		wantErr    error
	}{
		{
			name: "stale-mismatch", collected: collectedAt.Add(-time.Second),
			digest:     sha256.Sum256([]byte("stale")),
			wantReplay: replayStale, wantErr: errStaleReport,
		},
		{
			name: "equal-same-digest-recomputed-mismatch", collected: collectedAt,
			digest:     acceptedDigest,
			wantReplay: replayIdempotent, wantErr: errIdempotentReplay,
		},
		{
			name: "equal-conflict-mismatch", collected: collectedAt,
			digest:     sha256.Sum256([]byte("conflict")),
			wantReplay: replayConflict, wantErr: errReportConflict,
		},
		{
			name: "strictly-newer-mismatch", collected: collectedAt.Add(time.Second),
			digest:     sha256.Sum256([]byte("newer")),
			wantReplay: replayStrictlyNewer, wantErr: errDeviceIdentity,
		},
	} {
		t.Run(testCase.name, func(t *testing.T) {
			decision := app.decideDeviceUpdateLocked(node, deviceIngestRequest{
				DeviceID: "device-alpha", ProtocolMode: "device_v2",
				CollectedAt: testCase.collected, ReportedFQDN: &mismatch,
				RequestDigest: testCase.digest, HasRequestDigest: true,
				AssignGeneration: true,
			}, collectedAt)
			if decision.ReplayClass != testCase.wantReplay ||
				!errors.Is(decision.Err, testCase.wantErr) ||
				decision.ShouldIngest ||
				decision.ShouldRecordIdentityFailure {
				t.Fatalf("unexpected decision: %#v", decision)
			}
			if testCase.wantReplay != replayStrictlyNewer &&
				decision.IdentityClass != "unknown" {
				t.Fatalf("replay decision evaluated identity: %#v", decision)
			}
		})
	}
}

func TestDeviceEndpointReplayIdentityCrossProductDoesNotMutate(t *testing.T) {
	expected := "alpha.example.invalid"
	mismatch := "other.example.invalid"
	registry := testRegistry(
		testRegistryDevice("device-alpha", "Alpha", 10, true, "device_v2", &expected),
	)
	app := newStageCApp(t, registry, []contracts.CredentialRecord{
		activeTestCredentialRecord("device-alpha"),
	}, nil)
	collectedAt := time.Now().UTC().Truncate(time.Second)
	accepted := replaceEnvelopeField(
		t, validDeviceEnvelope(t, "device-alpha", &expected, 31),
		"collected_at", collectedAt.Format(time.RFC3339),
	)
	if response := performDeviceUpdateRequest(
		app, http.MethodPost, accepted, testCurrentToken, "device-alpha", true,
	); response.Code != http.StatusAccepted {
		t.Fatalf("initial report failed: %d %s", response.Code, response.Body.String())
	}
	beforeNode := *app.nodes["device-alpha"]
	beforeUpdateID := app.updateID.Load()
	beforePersistence, err := os.ReadFile(app.opts.PersistencePath)
	if err != nil {
		t.Fatal(err)
	}
	select {
	case <-app.statsWake:
	default:
	}

	testCases := []struct {
		name       string
		collected  time.Time
		fqdn       *string
		cpu        float64
		wantStatus int
		wantCode   string
	}{
		{
			name: "stale-matched", collected: collectedAt.Add(-time.Second),
			fqdn: &expected, cpu: 41, wantStatus: http.StatusConflict,
			wantCode: "stale_report",
		},
		{
			name: "stale-mismatch", collected: collectedAt.Add(-time.Second),
			fqdn: &mismatch, cpu: 42, wantStatus: http.StatusConflict,
			wantCode: "stale_report",
		},
		{
			name: "stale-missing", collected: collectedAt.Add(-time.Second),
			fqdn: nil, cpu: 43, wantStatus: http.StatusConflict,
			wantCode: "stale_report",
		},
		{
			name: "equal-changed-cpu", collected: collectedAt,
			fqdn: &expected, cpu: 51, wantStatus: http.StatusConflict,
			wantCode: "report_conflict",
		},
		{
			name: "equal-mismatch", collected: collectedAt,
			fqdn: &mismatch, cpu: 31, wantStatus: http.StatusConflict,
			wantCode: "report_conflict",
		},
		{
			name: "equal-missing", collected: collectedAt,
			fqdn: nil, cpu: 31, wantStatus: http.StatusConflict,
			wantCode: "report_conflict",
		},
	}
	for _, testCase := range testCases {
		t.Run(testCase.name, func(t *testing.T) {
			body := replaceEnvelopeField(
				t,
				validDeviceEnvelope(t, "device-alpha", testCase.fqdn, testCase.cpu),
				"collected_at",
				testCase.collected.Format(time.RFC3339),
			)
			response := performDeviceUpdateRequest(
				app, http.MethodPost, body,
				testCurrentToken, "device-alpha", true,
			)
			afterPersistence, readErr := os.ReadFile(app.opts.PersistencePath)
			if readErr != nil {
				t.Fatal(readErr)
			}
			if response.Code != testCase.wantStatus ||
				!strings.Contains(response.Body.String(), `"`+testCase.wantCode+`"`) ||
				!reflect.DeepEqual(beforeNode, *app.nodes["device-alpha"]) ||
				app.updateID.Load() != beforeUpdateID ||
				!bytes.Equal(beforePersistence, afterPersistence) ||
				len(app.statsWake) != 0 {
				t.Fatalf(
					"rejected replay mutated state: status=%d body=%s node=%#v",
					response.Code,
					response.Body.String(),
					app.nodes["device-alpha"],
				)
			}
		})
	}

	var dockerConflictEnvelope map[string]any
	if err := json.Unmarshal(accepted, &dockerConflictEnvelope); err != nil {
		t.Fatal(err)
	}
	dockerDomain := dockerConflictEnvelope["stats"].(map[string]any)["docker"].(map[string]any)
	dockerDomain["running"] = dockerDomain["running"].(float64) + 1
	dockerConflict, err := json.Marshal(dockerConflictEnvelope)
	if err != nil {
		t.Fatal(err)
	}
	response := performDeviceUpdateRequest(
		app, http.MethodPost, dockerConflict,
		testCurrentToken, "device-alpha", true,
	)
	afterDockerConflict, err := os.ReadFile(app.opts.PersistencePath)
	if err != nil {
		t.Fatal(err)
	}
	if response.Code != http.StatusConflict ||
		!strings.Contains(response.Body.String(), `"report_conflict"`) ||
		!reflect.DeepEqual(beforeNode, *app.nodes["device-alpha"]) ||
		!bytes.Equal(beforePersistence, afterDockerConflict) {
		t.Fatalf("equal-time Docker conflict mutated state: %d %s",
			response.Code, response.Body.String())
	}

	idempotent := performDeviceUpdateRequest(
		app, http.MethodPost, accepted,
		testCurrentToken, "device-alpha", true,
	)
	afterIdempotent, err := os.ReadFile(app.opts.PersistencePath)
	if err != nil {
		t.Fatal(err)
	}
	if idempotent.Code != http.StatusAccepted ||
		!reflect.DeepEqual(beforeNode, *app.nodes["device-alpha"]) ||
		app.updateID.Load() != beforeUpdateID ||
		!bytes.Equal(beforePersistence, afterIdempotent) ||
		len(app.statsWake) != 0 {
		t.Fatalf("idempotent replay mutated state: %d %s",
			idempotent.Code, idempotent.Body.String())
	}

	newerAt := collectedAt.Add(time.Second)
	for index, fqdn := range []*string{nil, &mismatch} {
		rejectedAt := newerAt.Add(time.Duration(index) * time.Second)
		rejectedNewer := replaceEnvelopeField(
			t, validDeviceEnvelope(t, "device-alpha", fqdn, 77+float64(index)),
			"collected_at", rejectedAt.Format(time.RFC3339),
		)
		response = performDeviceUpdateRequest(
			app, http.MethodPost, rejectedNewer,
			testCurrentToken, "device-alpha", true,
		)
		afterRejected, readErr := os.ReadFile(app.opts.PersistencePath)
		if readErr != nil {
			t.Fatal(readErr)
		}
		if response.Code != http.StatusForbidden ||
			!reflect.DeepEqual(beforeNode, *app.nodes["device-alpha"]) ||
			app.updateID.Load() != beforeUpdateID ||
			!bytes.Equal(beforePersistence, afterRejected) {
			t.Fatalf("newer FQDN rejection mutated accepted boundary: %d %s",
				response.Code, response.Body.String())
		}
	}
	newerAt = newerAt.Add(time.Second)
	corrected := replaceEnvelopeField(
		t, validDeviceEnvelope(t, "device-alpha", &expected, 88),
		"collected_at", newerAt.Format(time.RFC3339),
	)
	response = performDeviceUpdateRequest(
		app, http.MethodPost, corrected,
		testCurrentToken, "device-alpha", true,
	)
	if response.Code != http.StatusAccepted ||
		app.nodes["device-alpha"].Stats.CPU != 88 ||
		!app.nodes["device-alpha"].CollectedAt.Equal(newerAt) {
		t.Fatalf("corrected same-time report was not accepted: %d %s",
			response.Code, response.Body.String())
	}
}

func TestDeviceEndpointConcurrentEqualReportsCommitOnce(t *testing.T) {
	for _, testCase := range []struct {
		name      string
		cpus      []float64
		wantCodes map[int]int
	}{
		{
			name:      "same-digest",
			cpus:      []float64{31, 31, 31, 31, 31, 31, 31, 31},
			wantCodes: map[int]int{http.StatusAccepted: 8},
		},
		{
			name: "different-digest",
			cpus: []float64{31, 32},
			wantCodes: map[int]int{
				http.StatusAccepted: 1,
				http.StatusConflict: 1,
			},
		},
	} {
		t.Run(testCase.name, func(t *testing.T) {
			registry := testRegistry(
				testRegistryDevice("device-alpha", "Alpha", 10, true, "device_v2", nil),
			)
			app := newStageCApp(t, registry, []contracts.CredentialRecord{
				activeTestCredentialRecord("device-alpha"),
			}, nil)
			collectedAt := time.Now().UTC().Truncate(time.Second)
			start := make(chan struct{})
			results := make(chan int, len(testCase.cpus))
			var wait sync.WaitGroup
			for _, cpu := range testCase.cpus {
				body := replaceEnvelopeField(
					t, validDeviceEnvelope(t, "device-alpha", nil, cpu),
					"collected_at", collectedAt.Format(time.RFC3339),
				)
				wait.Add(1)
				go func(payload []byte) {
					defer wait.Done()
					<-start
					results <- performDeviceUpdateRequest(
						app, http.MethodPost, payload,
						testCurrentToken, "device-alpha", true,
					).Code
				}(body)
			}
			close(start)
			wait.Wait()
			close(results)
			gotCodes := make(map[int]int)
			for status := range results {
				gotCodes[status]++
			}
			node := app.nodes["device-alpha"]
			if !reflect.DeepEqual(gotCodes, testCase.wantCodes) ||
				node.LastAcceptedGeneration != 1 ||
				app.updateID.Load() != 1 {
				t.Fatalf(
					"concurrent replay committed more than once: codes=%v node=%#v update_id=%d",
					gotCodes, node, app.updateID.Load(),
				)
			}
		})
	}
}

func TestDeviceDurableCommitRollsBackOnPersistenceFailure(t *testing.T) {
	registry := testRegistry(
		testRegistryDevice("device-alpha", "Alpha", 10, true, "device_v2", nil),
	)
	app := newStageCApp(t, registry, []contracts.CredentialRecord{
		activeTestCredentialRecord("device-alpha"),
	}, nil)
	if err := app.PersistStats(); err != nil {
		t.Fatal(err)
	}
	if err := app.PersistStats(); err != nil {
		t.Fatal(err)
	}
	beforeNode := *app.nodes["device-alpha"]
	beforeUpdateID := app.updateID.Load()
	beforePrimary, err := os.ReadFile(app.opts.PersistencePath)
	if err != nil {
		t.Fatal(err)
	}
	if err := os.Remove(app.opts.PersistencePath + "~"); err != nil {
		t.Fatal(err)
	}
	target := filepath.Join(filepath.Dir(app.opts.PersistencePath), "unsafe-target")
	if err := os.WriteFile(target, []byte("unchanged"), 0o600); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(target, app.opts.PersistencePath+"~"); err != nil {
		t.Fatal(err)
	}
	now := time.Now().UTC().Truncate(time.Second)
	_, err = app.ingestDeviceUpdateAt(deviceIngestRequest{
		DeviceID: "device-alpha", ProtocolMode: "device_v2",
		CollectedAt: now, FlatStats: []byte(`{"cpu":99}`),
		RequestDigest:    sha256.Sum256([]byte("durable")),
		HasRequestDigest: true, AssignGeneration: true,
		PersistBeforeAck: true,
	}, now)
	afterPrimary, readErr := os.ReadFile(app.opts.PersistencePath)
	if readErr != nil {
		t.Fatal(readErr)
	}
	targetAfter, readErr := os.ReadFile(target)
	if readErr != nil {
		t.Fatal(readErr)
	}
	if err == nil ||
		!reflect.DeepEqual(beforeNode, *app.nodes["device-alpha"]) ||
		app.updateID.Load() != beforeUpdateID ||
		!bytes.Equal(beforePrimary, afterPrimary) ||
		string(targetAfter) != "unchanged" {
		t.Fatalf("failed durable commit was not rolled back: err=%v node=%#v",
			err, app.nodes["device-alpha"])
	}
}

func TestDeviceReplayBoundarySurvivesRestart(t *testing.T) {
	expected := "alpha.example.invalid"
	mismatch := "other.example.invalid"
	registry := testRegistry(
		testRegistryDevice("device-alpha", "Alpha", 10, true, "device_v2", &expected),
	)
	app := newStageCApp(t, registry, []contracts.CredentialRecord{
		activeTestCredentialRecord("device-alpha"),
	}, nil)
	collectedAt := time.Now().UTC().Truncate(time.Second).
		Add(123456789 * time.Nanosecond)
	body := replaceEnvelopeField(
		t, validDeviceEnvelope(t, "device-alpha", &expected, 57),
		"collected_at", collectedAt.Format(time.RFC3339Nano),
	)
	if response := performDeviceUpdateRequest(
		app, http.MethodPost, body, testCurrentToken, "device-alpha", true,
	); response.Code != http.StatusAccepted {
		t.Fatalf("initial report failed: %d %s", response.Code, response.Body.String())
	}
	restarted, err := NewApp(app.opts)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(restarted.Close)
	beforeGeneration := restarted.nodes["device-alpha"].LastAcceptedGeneration
	beforeNode := *restarted.nodes["device-alpha"]
	beforePersistence, err := os.ReadFile(restarted.opts.PersistencePath)
	if err != nil {
		t.Fatal(err)
	}
	if response := performDeviceUpdateRequest(
		restarted, http.MethodPost, body, testCurrentToken, "device-alpha", true,
	); response.Code != http.StatusAccepted {
		t.Fatalf("identical replay after restart was not idempotent: %d %s",
			response.Code, response.Body.String())
	}
	if restarted.nodes["device-alpha"].LastAcceptedGeneration != beforeGeneration {
		t.Fatal("restart replay advanced accepted generation")
	}
	conflict := replaceStatsEnvelopeField(t, body, "cpu", 99)
	response := performDeviceUpdateRequest(
		restarted, http.MethodPost, conflict, testCurrentToken, "device-alpha", true,
	)
	if response.Code != http.StatusConflict ||
		!strings.Contains(response.Body.String(), `"report_conflict"`) ||
		restarted.nodes["device-alpha"].Stats.CPU != 57 {
		t.Fatalf("restart accepted fractional same-time conflict: %d %s",
			response.Code, response.Body.String())
	}
	older := replaceEnvelopeField(
		t, validDeviceEnvelope(t, "device-alpha", &expected, 99),
		"collected_at", collectedAt.Add(-time.Second).Format(time.RFC3339),
	)
	response = performDeviceUpdateRequest(
		restarted, http.MethodPost, older, testCurrentToken, "device-alpha", true,
	)
	if response.Code != http.StatusConflict ||
		!strings.Contains(response.Body.String(), `"stale_report"`) ||
		restarted.nodes["device-alpha"].Stats.CPU != 57 {
		t.Fatalf("restart accepted stale report: %d %s", response.Code, response.Body.String())
	}
	for _, testCase := range []struct {
		name      string
		collected time.Time
		wantCode  string
	}{
		{
			name:      "stale-mismatch",
			collected: collectedAt.Add(-time.Second),
			wantCode:  "stale_report",
		},
		{
			name:      "equal-conflict-mismatch",
			collected: collectedAt,
			wantCode:  "report_conflict",
		},
	} {
		t.Run(testCase.name, func(t *testing.T) {
			payload := replaceEnvelopeField(
				t,
				validDeviceEnvelope(t, "device-alpha", &mismatch, 99),
				"collected_at",
				testCase.collected.Format(time.RFC3339Nano),
			)
			rejected := performDeviceUpdateRequest(
				restarted, http.MethodPost, payload,
				testCurrentToken, "device-alpha", true,
			)
			afterPersistence, readErr := os.ReadFile(restarted.opts.PersistencePath)
			if readErr != nil {
				t.Fatal(readErr)
			}
			if rejected.Code != http.StatusConflict ||
				!strings.Contains(rejected.Body.String(), `"`+testCase.wantCode+`"`) ||
				!reflect.DeepEqual(beforeNode, *restarted.nodes["device-alpha"]) ||
				!bytes.Equal(beforePersistence, afterPersistence) {
				t.Fatalf(
					"restart replay/FQDN ordering failed: status=%d body=%s",
					rejected.Code,
					rejected.Body.String(),
				)
			}
		})
	}
}

func TestRestoredEqualTimestampWithoutDigestFailsClosed(t *testing.T) {
	registry := testRegistry(
		testRegistryDevice("device-alpha", "Alpha", 10, true, "device_v2", nil),
	)
	app := newStageCApp(t, registry, []contracts.CredentialRecord{
		activeTestCredentialRecord("device-alpha"),
	}, nil)
	collectedAt := time.Now().UTC().Truncate(time.Second)
	if _, err := app.ingestDeviceUpdateAt(deviceIngestRequest{
		DeviceID: "device-alpha", ProtocolMode: "device_v2",
		CollectedAt: collectedAt, FlatStats: []byte(`{"cpu":17}`),
		Generation: 1,
	}, collectedAt); err != nil {
		t.Fatal(err)
	}
	if app.nodes["device-alpha"].HasLastRequestDigest {
		t.Fatal("test fixture unexpectedly has a request digest")
	}
	if err := app.PersistStats(); err != nil {
		t.Fatal(err)
	}
	restarted, err := NewApp(app.opts)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(restarted.Close)
	node := restarted.nodes["device-alpha"]
	if !node.Restored || node.HasLastRequestDigest {
		t.Fatalf("legacy persistence fixture did not restore as expected: %#v", node)
	}
	before, err := restarted.snapshotPersistenceV2(time.Unix(1_800_000_000, 0).UTC())
	if err != nil {
		t.Fatal(err)
	}
	beforeGeneration := node.LastAcceptedGeneration
	beforeLastSeen := node.LastSeen
	for _, cpu := range []float64{17, 99} {
		body := replaceEnvelopeField(
			t,
			validDeviceEnvelope(t, "device-alpha", nil, cpu),
			"collected_at",
			collectedAt.Format(time.RFC3339),
		)
		response := performDeviceUpdateRequest(
			restarted,
			http.MethodPost,
			body,
			testCurrentToken,
			"device-alpha",
			true,
		)
		if response.Code != http.StatusConflict ||
			!strings.Contains(response.Body.String(), `"report_conflict"`) {
			t.Fatalf(
				"equal timestamp without stored digest did not fail closed: %d %s",
				response.Code,
				response.Body.String(),
			)
		}
	}
	after, err := restarted.snapshotPersistenceV2(time.Unix(1_800_000_000, 0).UTC())
	if err != nil {
		t.Fatal(err)
	}
	if node.Stats.CPU != 17 ||
		node.LastAcceptedGeneration != beforeGeneration ||
		!node.LastSeen.Equal(beforeLastSeen) ||
		!reflect.DeepEqual(before, after) {
		t.Fatal("rejected digest-less equal-time replay mutated restored state")
	}
}

func TestDeviceReplayCanonicalizesNestedStatsPropertyOrder(t *testing.T) {
	registry := testRegistry(
		testRegistryDevice("device-alpha", "Alpha", 10, true, "device_v2", nil),
	)
	app := newStageCApp(t, registry, []contracts.CredentialRecord{
		activeTestCredentialRecord("device-alpha"),
	}, nil)
	collectedAt := time.Now().UTC().Truncate(time.Second)
	body := replaceEnvelopeField(
		t, validDeviceEnvelope(t, "device-alpha", nil, 61),
		"collected_at", collectedAt.Format(time.RFC3339),
	)
	reordered := reverseNestedStatsObject(t, body, "hardware")
	if bytes.Equal(body, reordered) {
		t.Fatal("test did not reorder nested stats JSON")
	}
	if response := performDeviceUpdateRequest(
		app, http.MethodPost, body, testCurrentToken, "device-alpha", true,
	); response.Code != http.StatusAccepted {
		t.Fatalf("initial report failed: %d %s", response.Code, response.Body.String())
	}
	beforeGeneration := app.nodes["device-alpha"].LastAcceptedGeneration
	response := performDeviceUpdateRequest(
		app, http.MethodPost, reordered, testCurrentToken, "device-alpha", true,
	)
	if response.Code != http.StatusAccepted ||
		app.nodes["device-alpha"].LastAcceptedGeneration != beforeGeneration ||
		app.nodes["device-alpha"].Stats.CPU != 61 {
		t.Fatalf("reordered idempotent report changed state: %d %s",
			response.Code, response.Body.String())
	}
}

func TestDeviceEndpointEnforcesClockSkewInBothDirections(t *testing.T) {
	cases := []struct {
		name   string
		offset time.Duration
		status int
	}{
		{name: "past-4m30s", offset: -4*time.Minute - 30*time.Second, status: http.StatusAccepted},
		{name: "past-5m30s", offset: -5*time.Minute - 30*time.Second, status: http.StatusBadRequest},
		{name: "future-4m30s", offset: 4*time.Minute + 30*time.Second, status: http.StatusAccepted},
		{name: "future-5m30s", offset: 5*time.Minute + 30*time.Second, status: http.StatusBadRequest},
	}
	for _, testCase := range cases {
		t.Run(testCase.name, func(t *testing.T) {
			registry := testRegistry(
				testRegistryDevice("device-alpha", "Alpha", 10, true, "device_v2", nil),
			)
			app := newStageCApp(t, registry, []contracts.CredentialRecord{
				activeTestCredentialRecord("device-alpha"),
			}, nil)
			body := replaceEnvelopeField(
				t, validDeviceEnvelope(t, "device-alpha", nil, 45),
				"collected_at",
				time.Now().UTC().Truncate(time.Second).
					Add(testCase.offset).Format(time.RFC3339),
			)
			response := performDeviceUpdateRequest(
				app, http.MethodPost, body,
				testCurrentToken, "device-alpha", true,
			)
			if response.Code != testCase.status {
				t.Fatalf("status=%d body=%s", response.Code, response.Body.String())
			}
			if testCase.status != http.StatusAccepted && app.nodes["device-alpha"].HasUpdate {
				t.Fatal("clock-skew rejection mutated device state")
			}
		})
	}
}

func TestExpiredReportCannotMutateIdentityState(t *testing.T) {
	expected := "alpha.example.invalid"
	reported := "wrong.example.invalid"
	registry := testRegistry(
		testRegistryDevice("device-alpha", "Alpha", 10, true, "device_v2", &expected),
	)
	app := newStageCApp(t, registry, []contracts.CredentialRecord{
		activeTestCredentialRecord("device-alpha"),
	}, nil)
	body := replaceEnvelopeField(
		t, validDeviceEnvelope(t, "device-alpha", &reported, 45),
		"collected_at",
		time.Now().UTC().Add(-MaxDeviceClockSkew-time.Second).Format(time.RFC3339),
	)
	response := performDeviceUpdateRequest(
		app, http.MethodPost, body,
		testCurrentToken, "device-alpha", true,
	)
	node := app.nodes["device-alpha"]
	if response.Code != http.StatusBadRequest ||
		node.IdentityError ||
		node.IdentityStatus != "unknown" ||
		node.HasUpdate {
		t.Fatalf("expired report mutated identity state: status=%d node=%#v",
			response.Code, node)
	}
}

func TestSanitizedMonitorTargetsRejectExecutableOrPathInjection(t *testing.T) {
	for _, monitor := range []struct {
		host string
		kind string
	}{
		{"http://example.invalid/health", "http"},
		{"https://192.0.2.10:8443/status", "https"},
		{"example.invalid:443", "tcp"},
		{"[2001:db8::1]:443", "tcp"},
	} {
		if !safeMonitorHost(monitor.host, monitor.kind) {
			t.Fatalf("safe monitor was rejected: %#v", monitor)
		}
	}
	for _, monitor := range []struct {
		host string
		kind string
	}{
		{"../../etc/passwd", "https"},
		{"file:///etc/passwd", "https"},
		{"https://user:password@example.invalid", "https"},
		{"https://example.invalid/#fragment", "https"},
		{"https://example.invalid/?token=secret", "https"},
		{"https://example.invalid/?access_token=secret", "https"},
		{"https://example.invalid/?refresh-token=secret", "https"},
		{"https://example.invalid/?client.secret=secret", "https"},
		{"https://example.invalid/?db_password=secret", "https"},
		{"https://example.invalid/?service_credential=secret", "https"},
		{"https://example.invalid/../admin", "https"},
		{"example.invalid:443", "command"},
		{"https://example.invalid", "tcp"},
	} {
		if safeMonitorHost(monitor.host, monitor.kind) {
			t.Fatalf("unsafe monitor was accepted: %#v", monitor)
		}
	}
}

func newStageCApp(
	t *testing.T,
	registry contracts.DeviceRegistry,
	credentials []contracts.CredentialRecord,
	mutateOptions func(*Options),
) *App {
	t.Helper()
	return newStageCAppWithConfig(t, minimalTestConfig(), registry, credentials, mutateOptions)
}

func newStageCAppWithConfig(
	t *testing.T,
	doc ConfigDocument,
	registry contracts.DeviceRegistry,
	credentials []contracts.CredentialRecord,
	mutateOptions func(*Options),
) *App {
	t.Helper()
	directory := t.TempDir()
	configPath := filepath.Join(directory, "config.json")
	statsPath := filepath.Join(directory, "stats.json")
	persistencePath := filepath.Join(directory, "state-v2.json")
	registryPath := filepath.Join(directory, "registry.json")
	mappingPath := filepath.Join(directory, "legacy-mapping.json")
	credentialDirectory := filepath.Join(directory, "credentials")
	if err := os.Mkdir(credentialDirectory, 0o700); err != nil {
		t.Fatal(err)
	}
	writeJSONTestFile(t, configPath, doc)
	writeJSONTestFile(t, registryPath, registry)
	writeJSONTestFile(t, mappingPath, contracts.LegacyMappingDocument{Version: 1})
	for _, record := range credentials {
		writeJSONTestFile(t, filepath.Join(credentialDirectory, record.DeviceID+".json"), record)
	}
	opts := Options{
		ConfigPath: configPath, StatsPath: statsPath,
		PersistencePath: persistencePath, RegistryPath: registryPath,
		LegacyMappingPath: mappingPath, DeviceCredentialsDir: credentialDirectory,
		DeviceEndpointEnabled: true, WebDir: directory,
		HTTPAddr: "127.0.0.1:0", AgentAddr: "127.0.0.1:0",
		AdminToken: "test-admin-token",
	}
	if mutateOptions != nil {
		mutateOptions(&opts)
	}
	app, err := NewApp(opts)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(app.Close)
	return app
}

func activeTestCredentialRecord(deviceID string) contracts.CredentialRecord {
	now := time.Now()
	return testCredentialRecord(
		deviceID,
		testCredentialSlot("current", testCurrentToken, now.Add(-time.Hour), now.Add(time.Hour)),
		testCredentialSlot("next", testNextToken, now.Add(-time.Minute), now.Add(2*time.Hour)),
	)
}

func validDeviceEnvelope(
	t *testing.T,
	deviceID string,
	reportedFQDN *string,
	cpu float64,
) []byte {
	t.Helper()
	var stats map[string]any
	if err := json.Unmarshal(readFixture(t, "update-normal.json"), &stats); err != nil {
		t.Fatal(err)
	}
	stats["cpu"] = cpu
	device := map[string]any{"id": deviceID}
	if reportedFQDN != nil {
		device["reported_fqdn"] = *reportedFQDN
	}
	envelope := map[string]any{
		"schema_version": 2,
		"device":         device,
		"collected_at":   time.Now().UTC().Format(time.RFC3339),
		"stats":          stats,
	}
	data, err := json.Marshal(envelope)
	if err != nil {
		t.Fatal(err)
	}
	return data
}

func addEnvelopeField(t *testing.T, body []byte, key string, value any) []byte {
	t.Helper()
	var envelope map[string]any
	if err := json.Unmarshal(body, &envelope); err != nil {
		t.Fatal(err)
	}
	envelope[key] = value
	data, err := json.Marshal(envelope)
	if err != nil {
		t.Fatal(err)
	}
	return data
}

func replaceEnvelopeField(t *testing.T, body []byte, key string, value any) []byte {
	return addEnvelopeField(t, body, key, value)
}

func replaceStatsEnvelopeField(t *testing.T, body []byte, key string, value any) []byte {
	t.Helper()
	var envelope map[string]any
	if err := json.Unmarshal(body, &envelope); err != nil {
		t.Fatal(err)
	}
	envelope["stats"].(map[string]any)[key] = value
	data, err := json.Marshal(envelope)
	if err != nil {
		t.Fatal(err)
	}
	return data
}

func reverseNestedStatsObject(t *testing.T, body []byte, name string) []byte {
	t.Helper()
	var envelope map[string]json.RawMessage
	if err := json.Unmarshal(body, &envelope); err != nil {
		t.Fatal(err)
	}
	var stats map[string]json.RawMessage
	if err := json.Unmarshal(envelope["stats"], &stats); err != nil {
		t.Fatal(err)
	}
	var fields map[string]json.RawMessage
	if err := json.Unmarshal(stats[name], &fields); err != nil {
		t.Fatal(err)
	}
	keys := make([]string, 0, len(fields))
	for key := range fields {
		keys = append(keys, key)
	}
	sort.Sort(sort.Reverse(sort.StringSlice(keys)))
	var nested bytes.Buffer
	nested.WriteByte('{')
	for index, key := range keys {
		if index > 0 {
			nested.WriteByte(',')
		}
		encodedKey, err := json.Marshal(key)
		if err != nil {
			t.Fatal(err)
		}
		nested.Write(encodedKey)
		nested.WriteByte(':')
		nested.Write(fields[key])
	}
	nested.WriteByte('}')
	stats[name] = nested.Bytes()
	encodedStats, err := json.Marshal(stats)
	if err != nil {
		t.Fatal(err)
	}
	envelope["stats"] = encodedStats
	data, err := json.Marshal(envelope)
	if err != nil {
		t.Fatal(err)
	}
	return data
}

func addDeviceEnvelopeField(t *testing.T, body []byte, key string, value any) []byte {
	t.Helper()
	var envelope map[string]any
	if err := json.Unmarshal(body, &envelope); err != nil {
		t.Fatal(err)
	}
	envelope["device"].(map[string]any)[key] = value
	data, err := json.Marshal(envelope)
	if err != nil {
		t.Fatal(err)
	}
	return data
}

func removeStatsEnvelopeField(t *testing.T, body []byte, key string) []byte {
	t.Helper()
	var envelope map[string]any
	if err := json.Unmarshal(body, &envelope); err != nil {
		t.Fatal(err)
	}
	delete(envelope["stats"].(map[string]any), key)
	data, err := json.Marshal(envelope)
	if err != nil {
		t.Fatal(err)
	}
	return data
}

func performDeviceUpdateRequest(
	app *App,
	method string,
	body []byte,
	token string,
	deviceID string,
	secure bool,
) *httptest.ResponseRecorder {
	request := newDeviceRequest(method, body, token, deviceID, secure)
	response := httptest.NewRecorder()
	app.router().ServeHTTP(response, request)
	return response
}

func newDeviceRequest(
	method string,
	body []byte,
	token string,
	deviceID string,
	secure bool,
) *http.Request {
	scheme := "http"
	if secure {
		scheme = "https"
	}
	request := httptest.NewRequest(
		method, scheme+"://example.invalid"+deviceUpdatePath, bytes.NewReader(body),
	)
	request.RemoteAddr = "127.0.0.1:40000"
	setDeviceHeaders(request, token, deviceID)
	return request
}

func setDeviceHeaders(request *http.Request, token string, deviceID string) {
	request.Header.Set("Content-Type", "application/json")
	if token != "" {
		request.Header.Set("Authorization", "Bearer "+token)
	}
	if deviceID != "" {
		request.Header.Set("X-HermesStatus-Device-ID", deviceID)
	}
}

func assertBoundedDeviceError(t *testing.T, response *httptest.ResponseRecorder) {
	t.Helper()
	if !strings.HasPrefix(response.Header().Get("Content-Type"), "application/json") {
		t.Fatalf("error response is not JSON: %#v", response.Header())
	}
	var public contracts.ErrorResponse
	if err := json.Unmarshal(response.Body.Bytes(), &public); err != nil {
		t.Fatal(err)
	}
	if err := contracts.ValidateErrorResponse(public); err != nil {
		t.Fatalf("error response is invalid: %#v err=%v", public, err)
	}
	if response.Body.Len() > 512 {
		t.Fatalf("error response is unbounded: %d", response.Body.Len())
	}
}

func stringPointer(value string) *string {
	return &value
}
