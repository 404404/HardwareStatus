package main

import (
	"context"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"
)

func TestKeystoneAPIStatus(t *testing.T) {
	now := time.Now()
	body := []byte(`{"app":"Keystone","aiport":{"enabled":true,"pairedCameras":[{"relayRunning":true,"analysisStream":{"status":"active"}},{"relayRunning":false,"analysisStream":{"status":"active"}}]}}`)
	target, err := decodeKeystoneAPI(body, "synthetic-target", now)
	if err != nil || target.State != "running" || target.Components["ai"] != "running" ||
		target.Cameras == nil || target.Cameras.Paired == nil || *target.Cameras.Paired != 2 ||
		target.Cameras.RelayRunning == nil || *target.Cameras.RelayRunning != 1 {
		t.Fatal("active status")
	}
	stopped := []byte(`{"app":"Keystone","aiport":{"enabled":true,"pairedCameras":[{"relayRunning":true,"analyzerStalled":true,"analysisStream":{"status":"active"}}]}}`)
	target, err = decodeKeystoneAPI(stopped, "synthetic-target", now)
	if err != nil || target.Components["ai"] != "stopped" {
		t.Fatal("stalled status")
	}
	disabled := []byte(`{"app":"Keystone","aiport":{"enabled":false}}`)
	target, err = decodeKeystoneAPI(disabled, "synthetic-target", now)
	if err != nil || target.Components["ai"] != "disabled" {
		t.Fatal("disabled status")
	}
	for _, bad := range []string{`{}`, `{"app":"Other","aiport":{"enabled":true,"pairedCameras":[]}}`, `{"app":"Keystone","aiport":{"enabled":true}}`} {
		if _, err := decodeKeystoneAPI([]byte(bad), "synthetic-target", now); err == nil {
			t.Fatal("invalid status accepted")
		}
	}
}

func TestKeystoneAPIEndpoint(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/redirect" {
			http.Redirect(w, r, "/api/status", http.StatusFound)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"app":"Keystone","aiport":{"enabled":true,"pairedCameras":[]}}`))
	}))
	defer srv.Close()
	opts := Options{KeystoneAPIURL: srv.URL + "/api/status", KeystoneTargetID: "synthetic-target"}
	if validateKeystoneAPIOptions(opts) != nil {
		t.Fatal("valid endpoint")
	}
	if _, err := readKeystoneAPI(context.Background(), opts.KeystoneAPIURL, opts.KeystoneTargetID, time.Now()); err != nil {
		t.Fatal("read endpoint")
	}
	if _, err := readKeystoneAPI(context.Background(), srv.URL+"/redirect", opts.KeystoneTargetID, time.Now()); err == nil {
		t.Fatal("redirect followed")
	}
	opts.KeystoneAPIURL += "?query=synthetic"
	if validateKeystoneAPIOptions(opts) == nil {
		t.Fatal("query accepted")
	}
	opts.KeystoneAPIURL = srv.URL + "/api/status"
	opts.KeystoneStatusPath = "synthetic-export"
	if validateKeystoneAPIOptions(opts) == nil {
		t.Fatal("ambiguous source accepted")
	}
}
