package main

import (
	"strings"
	"testing"
	"time"
)

func TestKeystoneSnapshotValidation(t *testing.T) {
	now := time.Date(2026, 12, 27, 12, 0, 0, 0, time.UTC)
	valid := `{"version":1,"targets":[{"target_id":"camera-site","observed_at":"2026-12-27T12:00:00Z","state":"running","cameras":{"online":2,"total":3},"components":{"reader":"running"}}]}`
	targets, err := decodeKeystone([]byte(valid), now)
	if err != nil || len(targets) != 1 || *targets[0].Cameras.Online != 2 {
		t.Fatalf("valid snapshot: %v", err)
	}
	paired := strings.Replace(valid, `"online":2,"total":3`, `"paired":3,"relay_running":2`, 1)
	if targets, err := decodeKeystone([]byte(paired), now); err != nil || *targets[0].Cameras.Paired != 3 || targets[0].Cameras.Online != nil {
		t.Fatalf("paired counts: %v", err)
	}
	metrics := strings.Replace(valid, `"online":2,"total":3`, `"paired":3`, 1)
	metrics = strings.Replace(metrics, `"components":`, `"frames":{"analyzed":20,"total":25},"smart_events":7,"components":`, 1)
	if targets, err := decodeKeystone([]byte(metrics), now); err != nil || targets[0].Frames == nil || *targets[0].Frames.Total != 25 || *targets[0].SmartEvents != 7 {
		t.Fatal("metric projection failed")
	}
	if _, err := decodeKeystone([]byte(strings.Replace(metrics, `"total":25`, `"total":1`, 1)), now); err == nil {
		t.Fatal("invalid frame counts accepted")
	}
	for _, raw := range []string{
		strings.Replace(valid, `"online":2`, `"online":4`, 1),
		strings.Replace(valid, `"running"`, `"unexpected"`, 1),
		strings.Replace(valid, "12:00:00Z", "12:05:00Z", 1),
		strings.Replace(valid, `"reader"`, `"token"`, 1),
		strings.Replace(valid, `"version":1`, `"version":1,"secret":"x"`, 1),
	} {
		if _, err := decodeKeystone([]byte(raw), now); err == nil {
			t.Fatal("invalid snapshot accepted")
		}
	}
}
