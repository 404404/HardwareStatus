package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"sync"
	"time"
)

const keystoneMaxBytes = 128 << 10
const keystoneFreshness = 3 * time.Minute

type KeystoneCameras struct {
	Online       *int `json:"online,omitempty"`
	Total        *int `json:"total,omitempty"`
	Paired       *int `json:"paired,omitempty"`
	RelayRunning *int `json:"relay_running,omitempty"`
}

type KeystoneFrames struct {
	Analyzed *int64 `json:"analyzed"`
	Total    *int64 `json:"total"`
}

type KeystoneTarget struct {
	TargetID    string            `json:"target_id"`
	ObservedAt  time.Time         `json:"observed_at"`
	State       string            `json:"state"`
	Cameras     *KeystoneCameras  `json:"cameras,omitempty"`
	Frames      *KeystoneFrames   `json:"frames,omitempty"`
	SmartEvents *int64            `json:"smart_events,omitempty"`
	Components  map[string]string `json:"components,omitempty"`
}

type keystoneDocument struct {
	Version int              `json:"version"`
	Targets []KeystoneTarget `json:"targets"`
}

type keystoneProjection struct {
	KeystoneTarget
	Stale bool `json:"stale"`
}

type keystoneCache struct {
	mu       sync.Mutex
	lastRead time.Time
	targets  []KeystoneTarget
	failed   bool
	fetching bool
	apiReady bool
}

func decodeKeystone(data []byte, now time.Time) ([]KeystoneTarget, error) {
	if len(data) > keystoneMaxBytes {
		return nil, errors.New("invalid keystone snapshot")
	}
	var doc keystoneDocument
	decoder := json.NewDecoder(bytes.NewReader(data))
	decoder.DisallowUnknownFields()
	if !json.Valid(data) || decoder.Decode(&doc) != nil || doc.Version != 1 || doc.Targets == nil || len(doc.Targets) > 64 {
		return nil, errors.New("invalid keystone snapshot")
	}
	seen := map[string]bool{}
	validState := func(state string) bool {
		return state == "running" || state == "stopped" || state == "unknown" || state == "disabled"
	}
	for _, target := range doc.Targets {
		if !topologyID.MatchString(target.TargetID) || seen[target.TargetID] || target.ObservedAt.IsZero() ||
			target.ObservedAt.After(now.Add(30*time.Second)) || !validState(target.State) {
			return nil, errors.New("invalid keystone target")
		}
		seen[target.TargetID] = true
		if c := target.Cameras; c != nil {
			validPair := func(a, b *int) bool { return a != nil && b != nil && *a >= 0 && *b >= *a && *b <= 10000 }
			if (c.Online != nil || c.Total != nil) && !validPair(c.Online, c.Total) ||
				c.RelayRunning != nil && !validPair(c.RelayRunning, c.Paired) ||
				c.Paired != nil && (*c.Paired < 0 || *c.Paired > 10000) ||
				c.Online == nil && c.Total == nil && c.RelayRunning == nil && c.Paired == nil {
				return nil, errors.New("invalid keystone camera counts")
			}
		}
		const maxCount int64 = 9007199254740991
		if f := target.Frames; f != nil && (f.Analyzed == nil || f.Total == nil || *f.Analyzed < 0 || *f.Total < *f.Analyzed || *f.Total > maxCount) {
			return nil, errors.New("invalid keystone frame counts")
		}
		if e := target.SmartEvents; e != nil && (*e < 0 || *e > maxCount) {
			return nil, errors.New("invalid keystone smart event count")
		}
		for name, state := range target.Components {
			if (name != "reader" && name != "relay" && name != "ai") || !validState(state) {
				return nil, errors.New("invalid keystone component")
			}
		}
	}
	return doc.Targets, nil
}

// The adapter reads only an explicitly configured local export. No remote
// endpoint, credential or production process is discovered automatically.
func (a *App) keystoneSnapshot(now time.Time) map[string]any {
	if a.opts.KeystoneAPIURL != "" {
		return a.keystoneAPISnapshot(now)
	}
	if a.opts.KeystoneStatusPath == "" {
		return nil
	}
	cache := &a.keystone
	cache.mu.Lock()
	defer cache.mu.Unlock()
	if cache.lastRead.IsZero() || now.Before(cache.lastRead) || now.Sub(cache.lastRead) >= 15*time.Second {
		data, err := secureReadBoundedDocument(a.opts.KeystoneStatusPath, keystoneMaxBytes)
		var targets []KeystoneTarget
		if err == nil {
			targets, err = decodeKeystone(data, now)
		}
		cache.lastRead, cache.failed, cache.targets = now, err != nil, targets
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
