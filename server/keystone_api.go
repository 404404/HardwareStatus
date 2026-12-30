package main

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/url"
	"time"
)

const maxKeystoneAPIBytes = 8 << 20

var errKeystoneAPI = errors.New("keystone status unavailable")

// The endpoint is explicitly configured by the operator. Never follow redirects
// or use an environment proxy for a potentially private status response.
var keystoneHTTPClient = func() *http.Client {
	transport := http.DefaultTransport.(*http.Transport).Clone()
	transport.Proxy = nil
	return &http.Client{
		Transport:     transport,
		Timeout:       4 * time.Second,
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
	}
}()

func validateKeystoneAPIOptions(opts Options) error {
	if opts.KeystoneAPIURL == "" && opts.KeystoneTargetID == "" {
		return nil
	}
	if opts.KeystoneStatusPath != "" || !topologyID.MatchString(opts.KeystoneTargetID) {
		return errKeystoneAPI
	}
	u, err := url.Parse(opts.KeystoneAPIURL)
	if err != nil || u == nil || (u.Scheme != "http" && u.Scheme != "https") ||
		u.Hostname() == "" || u.User != nil || u.Path != "/api/status" || u.RawPath != "" ||
		u.RawQuery != "" || u.ForceQuery || u.Fragment != "" || u.Opaque != "" {
		return errKeystoneAPI
	}
	return nil
}

type keystoneAPIStatus struct {
	App    string `json:"app"`
	AIPort *struct {
		Enabled       *bool `json:"enabled"`
		PairedCameras *[]struct {
			RelayRunning    *bool `json:"relayRunning"`
			AnalyzerStalled bool  `json:"analyzerStalled"`
			AnalysisStream  *struct {
				Status string `json:"status"`
			} `json:"analysisStream"`
		} `json:"pairedCameras"`
	} `json:"aiport"`
}

func readKeystoneAPI(ctx context.Context, endpoint, targetID string, now time.Time) (KeystoneTarget, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, endpoint, nil)
	if err != nil {
		return KeystoneTarget{}, errKeystoneAPI
	}
	req.Header.Set("Accept", "application/json")
	resp, err := keystoneHTTPClient.Do(req)
	if err != nil {
		return KeystoneTarget{}, errKeystoneAPI
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return KeystoneTarget{}, errKeystoneAPI
	}
	body, err := io.ReadAll(io.LimitReader(resp.Body, maxKeystoneAPIBytes+1))
	if err != nil || len(body) > maxKeystoneAPIBytes {
		return KeystoneTarget{}, errKeystoneAPI
	}
	return decodeKeystoneAPI(body, targetID, now)
}

func decodeKeystoneAPI(body []byte, targetID string, now time.Time) (KeystoneTarget, error) {
	var status keystoneAPIStatus
	if len(body) > maxKeystoneAPIBytes || !topologyID.MatchString(targetID) ||
		json.Unmarshal(body, &status) != nil || status.App != "Keystone" ||
		status.AIPort == nil || status.AIPort.Enabled == nil {
		return KeystoneTarget{}, errKeystoneAPI
	}
	target := KeystoneTarget{
		TargetID: targetID, ObservedAt: now.UTC(), State: "running",
		Components: map[string]string{"ai": "unknown"},
	}
	if !*status.AIPort.Enabled {
		target.Components["ai"] = "disabled"
		return target, nil
	}
	if status.AIPort.PairedCameras == nil || len(*status.AIPort.PairedCameras) > 10000 {
		return KeystoneTarget{}, errKeystoneAPI
	}
	cameras := *status.AIPort.PairedCameras
	paired, relaying := len(cameras), 0
	allRelayKnown, allActive, allStopped := true, len(cameras) > 0, len(cameras) > 0
	for _, camera := range cameras {
		if camera.RelayRunning == nil {
			allRelayKnown = false
		} else if *camera.RelayRunning {
			relaying++
		}
		state := ""
		if camera.AnalysisStream != nil {
			state = camera.AnalysisStream.Status
		}
		if camera.AnalyzerStalled {
			state = "stalled"
		}
		allActive = allActive && state == "active"
		allStopped = allStopped && (state == "stopped" || state == "failed" || state == "stalled")
	}
	target.Cameras = &KeystoneCameras{Paired: &paired}
	if allRelayKnown {
		target.Cameras.RelayRunning = &relaying
	}
	if allActive {
		target.Components["ai"] = "running"
	} else if allStopped {
		target.Components["ai"] = "stopped"
	}
	return target, nil
}

func (a *App) keystoneAPISnapshot(now time.Time) map[string]any {
	cache := &a.keystone
	cache.mu.Lock()
	defer cache.mu.Unlock()
	if !cache.fetching && (cache.lastRead.IsZero() || now.Before(cache.lastRead) || now.Sub(cache.lastRead) >= 15*time.Second) {
		cache.lastRead, cache.fetching = now, true
		go func() {
			ctx := a.ctx
			if ctx == nil {
				ctx = context.Background()
			}
			target, err := readKeystoneAPI(ctx, a.opts.KeystoneAPIURL, a.opts.KeystoneTargetID, time.Now())
			cache.mu.Lock()
			defer cache.mu.Unlock()
			cache.fetching, cache.apiReady, cache.failed = false, true, err != nil
			if err != nil {
				cache.targets = nil
			} else {
				cache.targets = []KeystoneTarget{target}
			}
		}()
	}
	if !cache.apiReady {
		return map[string]any{"status": "collecting", "targets": []keystoneProjection{}}
	}
	if cache.failed {
		return map[string]any{"status": "collection_failed", "targets": []keystoneProjection{}}
	}
	result := make([]keystoneProjection, 0, len(cache.targets))
	for _, target := range cache.targets {
		result = append(result, keystoneProjection{target, now.Sub(target.ObservedAt) > keystoneFreshness})
	}
	return map[string]any{"status": "available", "targets": result}
}
