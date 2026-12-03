package main

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"golang.org/x/sys/unix"
)

const tokensProfileFixture = `{
  "user":{"username":"public-user","isPrivate":false,"rank":0},
  "stats":{"totalTokens":12,"totalCost":0.25,"inputTokens":5,"outputTokens":7,"cacheReadTokens":0,"cacheWriteTokens":0,"reasoningTokens":0},
  "dateRange":{"start":"2026-12-01","end":"2026-12-02"},
  "chartRange":{"start":"2026-11-03","end":"2026-12-02"},
  "updatedAt":"2026-12-02T01:00:00Z",
  "submissionFreshness":{"lastUpdated":"2026-12-02T00:30:00Z","isStale":false},
  "contributions":[
    {"date":"2026-12-01","totals":{"tokens":0,"cost":0},"tokenBreakdown":{"input":0,"output":0,"cacheRead":0,"cacheWrite":0,"reasoning":0},"clients":[]},
    {"date":"2026-12-02","totals":{"tokens":12,"cost":0.25},"tokenBreakdown":{"input":5,"output":7,"cacheRead":0,"cacheWrite":0,"reasoning":0},"clients":[{"client":"sample-client","models":{"sample-model":{"tokens":12,"cost":0.25}}}]}
  ]
}`

func tokensTestConfig(enabled bool) TokensConfig {
	config := defaultTokensConfig()
	config.Enabled = enabled
	if enabled {
		config.Username = "public-user"
	}
	return config
}

func TestDecodeTokensConfigDefaultsAndFailClosed(t *testing.T) {
	config, err := decodeTokensConfig([]byte(`{"enabled":false}`))
	if err != nil || config.Enabled || config.AuthMode != "public" || config.CollectionIntervalSeconds != 600 || config.TimeoutSeconds != 15 || config.StaleThresholdSeconds != 1800 || config.HistoryWindowDays != 90 {
		t.Fatalf("unexpected defaults: %#v err=%v", config, err)
	}
	for _, input := range []string{
		`{"enabled":true,"username":"../other"}`,
		`{"enabled":true,"username":"public-user","api_url":"http://127.0.0.1"}`,
		`{"enabled":true,"username":"public-user","auth_mode":"token"}`,
		`{"enabled":true,"username":"public-user","collection_interval_seconds":1200,"stale_threshold_seconds":600}`,
		`{"enabled":true,"username":"public-user"} {}`,
	} {
		if _, err := decodeTokensConfig([]byte(input)); err == nil {
			t.Errorf("unsafe or invalid config was accepted: %s", input)
		}
	}
}

func TestParseTokensProfilePreservesZeroNullAndSourceDates(t *testing.T) {
	collectedAt := time.Date(2026, 12, 2, 2, 0, 0, 0, time.FixedZone("UTC+8", 8*60*60))
	result, err := parseTokensProfile([]byte(tokensProfileFixture), "public-user", 90, collectedAt)
	if err != nil {
		t.Fatal(err)
	}
	if result.Private || result.Snapshot.Account.Visibility != "public" || result.Snapshot.Totals.TotalTokens == nil || *result.Snapshot.Totals.TotalTokens != 12 || len(result.Snapshot.DailyRecords) != 2 {
		t.Fatalf("unexpected parsed profile: %#v", result)
	}
	if result.Snapshot.DailyRecords[0].Date != "2026-12-01" || result.Snapshot.DailyRecords[0].Usage.TotalTokens == nil || *result.Snapshot.DailyRecords[0].Usage.TotalTokens != 0 {
		t.Fatalf("source zero/date was not retained: %#v", result.Snapshot.DailyRecords[0])
	}
	if result.Snapshot.CollectedAt.Location() != time.UTC || len(result.MissingFields) != 0 {
		t.Fatalf("collection timestamp or completeness is wrong: %#v %#v", result.Snapshot.CollectedAt, result.MissingFields)
	}

	var partial map[string]any
	if err := json.Unmarshal([]byte(tokensProfileFixture), &partial); err != nil {
		t.Fatal(err)
	}
	contributions := partial["contributions"].([]any)
	last := contributions[1].(map[string]any)
	delete(last["tokenBreakdown"].(map[string]any), "cacheWrite")
	body, _ := json.Marshal(partial)
	partialResult, err := parseTokensProfile(body, "public-user", 90, collectedAt)
	if err != nil || len(partialResult.MissingFields) == 0 || partialResult.Snapshot.DailyRecords[1].Usage.CacheWriteTokens != nil {
		t.Fatalf("missing metric was zero-filled or rejected: %#v err=%v", partialResult, err)
	}
}

func TestParseTokensProfileRequiresVerifiedPublicIdentity(t *testing.T) {
	private := strings.Replace(tokensProfileFixture, `"isPrivate":false`, `"isPrivate":true`, 1)
	result, err := parseTokensProfile([]byte(private), "public-user", 90, time.Now())
	if err != nil || !result.Private || result.Snapshot.Account.Username != "" {
		t.Fatalf("private response must signal revocation without a snapshot: %#v err=%v", result, err)
	}
	for _, invalid := range []string{
		strings.Replace(tokensProfileFixture, `,"isPrivate":false`, "", 1),
		strings.Replace(tokensProfileFixture, `"username":"public-user"`, `"username":"other-user"`, 1),
		strings.Replace(tokensProfileFixture, `"date":"2026-12-02"`, `"date":"2026-02-30"`, 1),
	} {
		if _, err := parseTokensProfile([]byte(invalid), "public-user", 90, time.Now()); err == nil {
			t.Fatal("invalid identity, visibility, or date was accepted")
		}
	}
}

func TestMinimalPrivacyRevocationIsIdentityBoundBeforePublicStatistics(t *testing.T) {
	private := `{"user":{"username":"public-user","isPrivate":true}}`
	result, err := parseTokensProfile([]byte(private), "public-user", 90, time.Now().UTC())
	if err != nil || !result.Private || result.Snapshot.Account.Username != "" {
		t.Fatalf("minimal matching private response must revoke before public fields are required: %#v err=%v", result, err)
	}

	wrongIdentity := `{"user":{"username":"someone-else","isPrivate":true}}`
	if result, err := parseTokensProfile([]byte(wrongIdentity), "public-user", 90, time.Now().UTC()); err == nil || result.Private {
		t.Fatalf("a private response for another identity must not revoke this account: %#v err=%v", result, err)
	}

	unknownVisibility := `{"user":{"username":"public-user"}}`
	if result, err := parseTokensProfile([]byte(unknownVisibility), "public-user", 90, time.Now().UTC()); err == nil || result.Private {
		t.Fatalf("missing visibility must not be treated as a verified private or public response: %#v err=%v", result, err)
	}
}

func TestEveryAllowedMissingFieldSurvivesAPIProjectionAndRestart(t *testing.T) {
	type omission struct {
		name string
		path []string
		want string
	}
	omissions := []omission{
		{"updatedAt", []string{"updatedAt"}, "/updatedAt"},
		{"submission lastUpdated", []string{"submissionFreshness", "lastUpdated"}, "/submissionFreshness/lastUpdated"},
		{"submission isStale", []string{"submissionFreshness", "isStale"}, "/submissionFreshness/isStale"},
		{"user rank", []string{"user", "rank"}, "/user/rank"},
		{"stats totalTokens", []string{"stats", "totalTokens"}, "/stats/totalTokens"},
		{"stats totalCost", []string{"stats", "totalCost"}, "/stats/totalCost"},
		{"stats inputTokens", []string{"stats", "inputTokens"}, "/stats/inputTokens"},
		{"stats outputTokens", []string{"stats", "outputTokens"}, "/stats/outputTokens"},
		{"stats cacheReadTokens", []string{"stats", "cacheReadTokens"}, "/stats/cacheReadTokens"},
		{"stats cacheWriteTokens", []string{"stats", "cacheWriteTokens"}, "/stats/cacheWriteTokens"},
		{"stats reasoningTokens", []string{"stats", "reasoningTokens"}, "/stats/reasoningTokens"},
		{"daily totals tokens", []string{"contributions", "1", "totals", "tokens"}, "/contributions/1/totals/tokens"},
		{"daily totals cost", []string{"contributions", "1", "totals", "cost"}, "/contributions/1/totals/cost"},
		{"daily input", []string{"contributions", "1", "tokenBreakdown", "input"}, "/contributions/1/tokenBreakdown/input"},
		{"daily output", []string{"contributions", "1", "tokenBreakdown", "output"}, "/contributions/1/tokenBreakdown/output"},
		{"daily cacheRead", []string{"contributions", "1", "tokenBreakdown", "cacheRead"}, "/contributions/1/tokenBreakdown/cacheRead"},
		{"daily cacheWrite", []string{"contributions", "1", "tokenBreakdown", "cacheWrite"}, "/contributions/1/tokenBreakdown/cacheWrite"},
		{"daily reasoning", []string{"contributions", "1", "tokenBreakdown", "reasoning"}, "/contributions/1/tokenBreakdown/reasoning"},
		{"daily clients", []string{"contributions", "1", "clients"}, "/contributions/1/clients"},
		{"model tokens", []string{"contributions", "1", "clients", "0", "models", "sample-model", "tokens"}, "/contributions/1/clients/0/models/0/tokens"},
		{"model cost", []string{"contributions", "1", "clients", "0", "models", "sample-model", "cost"}, "/contributions/1/clients/0/models/0/cost"},
	}

	configPath := filepath.Join(t.TempDir(), "tokens-config.json")
	configData, err := json.Marshal(tokensTestConfig(true))
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(configPath, configData, 0o600); err != nil {
		t.Fatal(err)
	}
	app := newTestApp(t, minimalTestConfig())
	router := app.router()
	now := time.Date(2026, 12, 3, 3, 0, 0, 0, time.UTC)
	for _, test := range omissions {
		t.Run(test.name, func(t *testing.T) {
			var upstream map[string]any
			if err := json.Unmarshal([]byte(tokensProfileFixture), &upstream); err != nil {
				t.Fatal(err)
			}
			var parent any = upstream
			for _, part := range test.path[:len(test.path)-1] {
				switch value := parent.(type) {
				case map[string]any:
					parent = value[part]
				case []any:
					index, parseErr := strconv.Atoi(part)
					if parseErr != nil || index < 0 || index >= len(value) {
						t.Fatalf("bad fixture path %v", test.path)
					}
					parent = value[index]
				default:
					t.Fatalf("bad fixture path %v", test.path)
				}
			}
			last := test.path[len(test.path)-1]
			switch value := parent.(type) {
			case map[string]any:
				delete(value, last)
			case []any:
				index, parseErr := strconv.Atoi(last)
				if parseErr != nil || index < 0 || index >= len(value) {
					t.Fatalf("bad fixture path %v", test.path)
				}
				value[index] = nil
			default:
				t.Fatalf("bad fixture path %v", test.path)
			}
			body, err := json.Marshal(upstream)
			if err != nil {
				t.Fatal(err)
			}
			parsed, err := parseTokensProfile(body, "public-user", 90, now)
			if err != nil || len(parsed.MissingFields) != 1 || parsed.MissingFields[0] != test.want {
				t.Fatalf("upstream omission did not produce its exact partial path: got=%v err=%v want=%s", parsed.MissingFields, err, test.want)
			}
			state := TokensStateDocument{
				SchemaVersion: tokensStateSchemaVersion, AccountKey: tokensAccountKeyPointer("public-user"),
				Collector:        TokensCollectorState{Status: "partial", LastAttemptAt: timePointer(now), LastSuccessAt: timePointer(now), LastError: &TokensError{Code: "partial_data", OccurredAt: now}, MissingFields: parsed.MissingFields},
				LastGoodSnapshot: &parsed.Snapshot,
			}
			if err := validateTokensState(&state); err != nil {
				t.Fatalf("partial state rejected before persistence: %v", err)
			}

			statePath := filepath.Join(t.TempDir(), "tokens-state.json")
			collector := newTokensCollector(configPath, statePath, nil)
			collector.mu.Lock()
			collector.state = state
			collector.mu.Unlock()
			app.tokens = collector
			response := performRequest(router, http.MethodGet, "/json/global/tokens.json", "", "")
			if response.Code != http.StatusOK || !strings.Contains(response.Body.String(), test.want) || !strings.Contains(response.Body.String(), `"status":"partial"`) {
				t.Fatalf("API projection lost partial evidence: status=%d body=%s", response.Code, response.Body.String())
			}
			if err := writeTokensState(statePath, mustJSON(t, state), false); err != nil {
				t.Fatalf("partial state persistence rejected: %v", err)
			}
			restarted := newTokensCollector(configPath, statePath, nil)
			restored, enabled := restarted.Snapshot(now.Add(time.Minute))
			if !enabled || restored.Collector.Status != "partial" || len(restored.Collector.MissingFields) != 1 || restored.Collector.MissingFields[0] != test.want || restored.LastGoodSnapshot == nil {
				t.Fatalf("partial evidence did not survive restart: enabled=%t state=%#v", enabled, restored)
			}
		})
	}
}

func mustJSON(t *testing.T, value any) []byte {
	t.Helper()
	data, err := json.Marshal(value)
	if err != nil {
		t.Fatal(err)
	}
	return data
}

func TestClientAggregateKeepsKnownTokenAndCostMetricsIndependent(t *testing.T) {
	withoutCost := strings.Replace(tokensProfileFixture, `"sample-model":{"tokens":12,"cost":0.25}`, `"sample-model":{"tokens":12}`, 1)
	parsed, err := parseTokensProfile([]byte(withoutCost), "public-user", 90, time.Now().UTC())
	if err != nil {
		t.Fatal(err)
	}
	client := parsed.Snapshot.DailyRecords[1].Clients[0]
	if client.Tokens == nil || *client.Tokens != 12 || client.EstimatedCost != nil {
		t.Fatalf("missing model cost must not erase known client tokens: %#v", client)
	}

	withoutTokens := strings.Replace(tokensProfileFixture, `"sample-model":{"tokens":12,"cost":0.25}`, `"sample-model":{"cost":0.25}`, 1)
	parsed, err = parseTokensProfile([]byte(withoutTokens), "public-user", 90, time.Now().UTC())
	if err != nil {
		t.Fatal(err)
	}
	client = parsed.Snapshot.DailyRecords[1].Clients[0]
	if client.Tokens != nil || client.EstimatedCost == nil || *client.EstimatedCost != 0.25 {
		t.Fatalf("missing model tokens must not erase known client cost: %#v", client)
	}
}

func TestTokensRejectDuplicateClientIdentityAndUnsafeMetricTotals(t *testing.T) {
	duplicate := strings.Replace(tokensProfileFixture, `{"client":"sample-client","models":{"sample-model":{"tokens":12,"cost":0.25}}}`, `{"client":"sample-client","models":{"sample-model":{"tokens":12,"cost":0.25}}},{"client":"sample-client","models":{"sample-model":{"tokens":1,"cost":0.01}}}`, 1)
	if _, err := parseTokensProfile([]byte(duplicate), "public-user", 90, time.Now().UTC()); err == nil {
		t.Fatal("duplicate client identities in a contribution must be rejected")
	}
	for _, modelValues := range []string{
		`{"sample-model":{"tokens":-1,"cost":0.25}}`,
		`{"sample-model":{"tokens":9007199254740992,"cost":0.25}}`,
		`{"alpha":{"tokens":9007199254740991,"cost":0},"beta":{"tokens":1,"cost":0}}`,
		`{"alpha":{"tokens":1,"cost":900000000},"beta":{"tokens":1,"cost":200000000}}`,
	} {
		invalid := strings.Replace(tokensProfileFixture, `{"sample-model":{"tokens":12,"cost":0.25}}`, modelValues, 1)
		if _, err := parseTokensProfile([]byte(invalid), "public-user", 90, time.Now().UTC()); err == nil {
			t.Errorf("unsafe model/client metric accepted: %s", modelValues)
		}
	}
}

func TestTokensFetcherUsesFixedAllPeriodAndRejectsRedirects(t *testing.T) {
	var sawPath, sawPeriod string
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		sawPath, sawPeriod = r.URL.Path, r.URL.Query().Get("period")
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(tokensProfileFixture))
	}))
	defer upstream.Close()
	collector := newTokensCollector(filepath.Join(t.TempDir(), "missing.json"), filepath.Join(t.TempDir(), "tokens.json"), nil)
	collector.endpoint = upstream.URL + "/api/users/"
	collector.client = upstream.Client()
	result, failure := collector.fetchOnce(context.Background(), tokensTestConfig(true), time.Now().UTC())
	if failure != nil || result.Snapshot.Account.Username != "public-user" || sawPath != "/api/users/public-user" || sawPeriod != "all" {
		t.Fatalf("fixed profile request did not validate: path=%q period=%q result=%#v failure=%#v", sawPath, sawPeriod, result, failure)
	}

	redirect := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		http.Redirect(w, r, "https://example.invalid/", http.StatusFound)
	}))
	defer redirect.Close()
	collector.endpoint = redirect.URL + "/api/users/"
	collector.client = newTokensHTTPClient(time.Second)
	_, failure = collector.fetchOnce(context.Background(), tokensTestConfig(true), time.Now().UTC())
	if failure == nil || failure.code != "invalid_response" {
		t.Fatalf("redirect was followed or accepted: %#v", failure)
	}
}

func TestTokensReloadCancelsOldWorkerBeforeAccountSwitchAndDisable(t *testing.T) {
	directory := t.TempDir()
	configPath := filepath.Join(directory, "tokens-config.json")
	statePath := filepath.Join(directory, "tokens-state.json")
	writeConfig := func(t *testing.T, config TokensConfig) {
		t.Helper()
		data, err := json.Marshal(config)
		if err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(configPath, data, 0o600); err != nil {
			t.Fatal(err)
		}
	}

	oldConfig := tokensTestConfig(true)
	oldConfig.Username = "old-user"
	writeConfig(t, oldConfig)
	oldStarted := make(chan struct{}, 2)
	oldCancelled := make(chan struct{}, 2)
	newObserved := make(chan struct{}, 2)
	var oldRequests atomic.Int32
	var newRequests atomic.Int32
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/api/users/old-user":
			oldRequests.Add(1)
			oldStarted <- struct{}{}
			<-r.Context().Done()
			oldCancelled <- struct{}{}
		case "/api/users/new-user":
			newRequests.Add(1)
			newObserved <- struct{}{}
			w.Header().Set("Content-Type", "application/json")
			body := strings.Replace(tokensProfileFixture, `"username":"public-user"`, `"username":"new-user"`, 1)
			_, _ = io.WriteString(w, body)
		default:
			http.NotFound(w, r)
		}
	}))
	defer upstream.Close()

	collector := newTokensCollector(configPath, statePath, nil)
	collector.endpoint = upstream.URL + "/api/users/"
	collector.client = upstream.Client()
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	defer collector.Stop()
	collector.Start(ctx)
	select {
	case <-oldStarted:
	case <-time.After(2 * time.Second):
		t.Fatal("initial account request did not start")
	}
	collector.mu.RLock()
	initialWorkerDone := collector.workerDone
	collector.mu.RUnlock()
	collector.Start(ctx)
	collector.Start(ctx)
	collector.mu.RLock()
	workerDoneAfterRepeatedStart := collector.workerDone
	collector.mu.RUnlock()
	if initialWorkerDone == nil || workerDoneAfterRepeatedStart != initialWorkerDone || oldRequests.Load() != 1 {
		t.Fatalf("repeated Start created another collector worker: done_same=%t requests=%d", workerDoneAfterRepeatedStart == initialWorkerDone, oldRequests.Load())
	}

	newConfig := oldConfig
	newConfig.Username = "new-user"
	writeConfig(t, newConfig)
	collector.Reload(ctx)
	select {
	case <-oldCancelled:
	case <-time.After(2 * time.Second):
		t.Fatal("reload did not cancel and join the old account request")
	}
	select {
	case <-newObserved:
	case <-time.After(2 * time.Second):
		t.Fatal("new account request did not start after reload")
	}
	deadline := time.Now().Add(2 * time.Second)
	for time.Now().Before(deadline) {
		state, ok := collector.Snapshot(time.Now().UTC())
		if ok && state.LastGoodSnapshot != nil {
			if state.LastGoodSnapshot.Account.Username != "new-user" {
				t.Fatalf("old account snapshot crossed the account boundary: %#v", state.LastGoodSnapshot.Account)
			}
			break
		}
		time.Sleep(10 * time.Millisecond)
	}
	state, ok := collector.Snapshot(time.Now().UTC())
	if !ok || state.LastGoodSnapshot == nil || state.LastGoodSnapshot.Account.Username != "new-user" {
		t.Fatalf("new account snapshot was not committed: ok=%t state=%#v", ok, state)
	}
	if got := newRequests.Load(); got != 1 {
		t.Fatalf("collector performed unexpected duplicate new-account requests: %d", got)
	}

	disabled := defaultTokensConfig()
	writeConfig(t, disabled)
	collector.Reload(ctx)
	requestsAtDisable := newRequests.Load()
	if collector.Enabled() {
		t.Fatal("disabled configuration left the collector enabled")
	}
	if _, visible := collector.Snapshot(time.Now().UTC()); visible {
		t.Fatal("disabled collector exposed its cached snapshot")
	}
	collector.mu.RLock()
	workerStopped := collector.workerDone == nil && collector.workerCancel == nil
	collector.mu.RUnlock()
	if !workerStopped || newRequests.Load() != requestsAtDisable {
		t.Fatalf("disabled collector still had a worker or made another request: stopped=%t before=%d after=%d", workerStopped, requestsAtDisable, newRequests.Load())
	}
}

func TestTokensFetchClassifiesHTTPAndPayloadFailures(t *testing.T) {
	tests := []struct {
		name       string
		status     int
		content    string
		body       string
		retryAfter string
		wantCode   string
		purge      bool
		retryable  bool
	}{
		{name: "unauthorized revokes", status: http.StatusUnauthorized, wantCode: "access_denied", purge: true},
		{name: "forbidden revokes", status: http.StatusForbidden, wantCode: "access_denied", purge: true},
		{name: "missing profile revokes", status: http.StatusNotFound, wantCode: "user_not_found", purge: true},
		{name: "rate limit", status: http.StatusTooManyRequests, retryAfter: "60", wantCode: "rate_limited"},
		{name: "server error retries", status: http.StatusServiceUnavailable, wantCode: "upstream_unavailable", retryable: true},
		{name: "client error is invalid", status: http.StatusBadRequest, wantCode: "invalid_response"},
		{name: "wrong media type", status: http.StatusOK, content: "text/plain", body: tokensProfileFixture, wantCode: "invalid_response"},
		{name: "oversized response", status: http.StatusOK, content: "application/json", body: strings.Repeat("x", tokensBodyLimit+1), wantCode: "response_too_large"},
	}
	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
				w.Header().Set("Content-Type", test.content)
				if test.retryAfter != "" {
					w.Header().Set("Retry-After", test.retryAfter)
				}
				w.WriteHeader(test.status)
				_, _ = io.WriteString(w, test.body)
			}))
			defer server.Close()
			collector := newTokensCollector(filepath.Join(t.TempDir(), "missing.json"), filepath.Join(t.TempDir(), "state.json"), nil)
			collector.endpoint = server.URL + "/api/users/"
			collector.client = server.Client()
			_, failure := collector.fetchOnce(context.Background(), tokensTestConfig(true), time.Now().UTC())
			if failure == nil || failure.code != test.wantCode || failure.purge != test.purge || failure.retryable != test.retryable {
				t.Fatalf("unexpected failure classification: %#v", failure)
			}
			if test.status == http.StatusTooManyRequests && (failure.retryAt == nil || !failure.retryAt.After(time.Now())) {
				t.Fatalf("Retry-After was not retained: %#v", failure)
			}
		})
	}
}

func TestTokensTLSAndRequestTimeoutAreSeparated(t *testing.T) {
	tlsServer := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		_, _ = io.WriteString(w, tokensProfileFixture)
	}))
	defer tlsServer.Close()
	collector := newTokensCollector(filepath.Join(t.TempDir(), "missing.json"), filepath.Join(t.TempDir(), "state.json"), nil)
	collector.endpoint = tlsServer.URL + "/api/users/"
	collector.client = newTokensHTTPClient(time.Second)
	_, failure := collector.fetchOnce(context.Background(), tokensTestConfig(true), time.Now().UTC())
	if failure == nil || failure.code != "tls_failure" || failure.retryable {
		t.Fatalf("untrusted TLS was not distinguished: %#v", failure)
	}

	slowServer := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		time.Sleep(150 * time.Millisecond)
		w.Header().Set("Content-Type", "application/json")
		_, _ = io.WriteString(w, tokensProfileFixture)
	}))
	defer slowServer.Close()
	collector.endpoint = slowServer.URL + "/api/users/"
	collector.client = newTokensHTTPClient(20 * time.Millisecond)
	_, failure = collector.fetchOnce(context.Background(), tokensTestConfig(true), time.Now().UTC())
	if failure == nil || failure.code != "upstream_unavailable" || !failure.retryable {
		t.Fatalf("request timeout was not classified as transient: %#v", failure)
	}
}

func TestTokensStatePersistenceStaleRedactionAndAccountBinding(t *testing.T) {
	directory := t.TempDir()
	configPath := filepath.Join(directory, "tokens-config.json")
	statePath := filepath.Join(directory, "tokens-state.json")
	configData, _ := json.Marshal(tokensTestConfig(true))
	if err := os.WriteFile(configPath, configData, 0o600); err != nil {
		t.Fatal(err)
	}
	collector := newTokensCollector(configPath, statePath, nil)
	parsed, err := parseTokensProfile([]byte(tokensProfileFixture), "public-user", 90, time.Now().UTC())
	if err != nil {
		t.Fatal(err)
	}
	now := time.Now().UTC()
	collector.mu.Lock()
	collector.state = TokensStateDocument{SchemaVersion: tokensStateSchemaVersion, AccountKey: tokensAccountKeyPointer("public-user"), Collector: TokensCollectorState{Status: "available", LastAttemptAt: timePointer(now), LastSuccessAt: timePointer(now), MissingFields: []string{}}, LastGoodSnapshot: &parsed.Snapshot}
	collector.persistLocked(false)
	collector.mu.Unlock()

	restarted := newTokensCollector(configPath, statePath, nil)
	loaded, enabled := restarted.Snapshot(now.Add(time.Minute))
	if !enabled || loaded.LastGoodSnapshot == nil || loaded.LastGoodSnapshot.Account.Username != "public-user" {
		t.Fatalf("same-account persisted snapshot did not restore: %#v", loaded)
	}
	stale, enabled := restarted.Snapshot(now.Add(31 * time.Minute))
	if !enabled || stale.Collector.Status != "stale" || stale.LastGoodSnapshot != nil {
		t.Fatalf("stale snapshot was exposed: %#v", stale)
	}

	wrongConfig := tokensTestConfig(true)
	wrongConfig.Username = "different-user"
	wrongData, _ := json.Marshal(wrongConfig)
	if err := os.WriteFile(configPath, wrongData, 0o600); err != nil {
		t.Fatal(err)
	}
	wrongAccount := newTokensCollector(configPath, statePath, nil)
	state, enabled := wrongAccount.Snapshot(now)
	if !enabled || state.LastGoodSnapshot != nil {
		t.Fatalf("snapshot crossed account boundary: %#v", state)
	}
}

func TestParseTokensProfileAllowsAccountWithNoDailyHistory(t *testing.T) {
	var upstream map[string]any
	if err := json.Unmarshal([]byte(tokensProfileFixture), &upstream); err != nil {
		t.Fatal(err)
	}
	upstream["dateRange"] = map[string]any{"start": nil, "end": nil}
	upstream["contributions"] = []any{}
	body, err := json.Marshal(upstream)
	if err != nil {
		t.Fatal(err)
	}
	result, err := parseTokensProfile(body, "public-user", 90, time.Now().UTC())
	if err != nil {
		t.Fatalf("empty-history public account was rejected: %v", err)
	}
	if result.Snapshot.UpstreamRanges.DateRange.Start != nil || result.Snapshot.UpstreamRanges.DateRange.End != nil || len(result.Snapshot.DailyRecords) != 0 {
		t.Fatalf("empty upstream range was fabricated: %#v", result.Snapshot)
	}
}

func TestFirstRateLimitRetryAfterSurvivesRestart(t *testing.T) {
	directory := t.TempDir()
	configPath := filepath.Join(directory, "tokens-config.json")
	statePath := filepath.Join(directory, "tokens-state.json")
	configData, err := json.Marshal(tokensTestConfig(true))
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(configPath, configData, 0o600); err != nil {
		t.Fatal(err)
	}
	now := time.Date(2026, 12, 2, 3, 0, 0, 0, time.UTC)
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Retry-After", "3600")
		http.Error(w, "rate limited", http.StatusTooManyRequests)
	}))
	defer upstream.Close()
	collector := newTokensCollector(configPath, statePath, nil)
	collector.endpoint = upstream.URL + "/api/users/"
	collector.client = upstream.Client()
	collector.now = func() time.Time { return now }
	collector.poll(context.Background())

	restarted := newTokensCollector(configPath, statePath, nil)
	restarted.now = func() time.Time { return now.Add(time.Minute) }
	state, enabled := restarted.Snapshot(now.Add(time.Minute))
	if !enabled || state.Collector.Status != "unavailable" || state.LastGoodSnapshot != nil || state.Collector.RetryNotBeforeAt == nil {
		t.Fatalf("first 429 state was not restored: %#v", state)
	}
	wantRetry := now.Add(time.Hour)
	if !state.Collector.RetryNotBeforeAt.Equal(wantRetry) || tokensRetryWait(state.Collector.RetryNotBeforeAt, now.Add(time.Minute)) != 59*time.Minute {
		t.Fatalf("Retry-After was not preserved across restart: got=%v want=%v", state.Collector.RetryNotBeforeAt, wantRetry)
	}
	if state.Collector.RateLimitStreak != 1 || state.Collector.RetryStreak != 0 {
		t.Fatalf("rate-limit and generic retry streaks were conflated: %#v", state.Collector)
	}

	// An unrelated configuration reload must retain the persisted upstream
	// backoff rather than treating reload as permission to retry early.
	reloadCtx, cancel := context.WithCancel(context.Background())
	cancel()
	restarted.Reload(reloadCtx)
	restarted.Stop()
	reloaded, enabled := restarted.Snapshot(now.Add(time.Minute))
	if !enabled || reloaded.Collector.RetryNotBeforeAt == nil || !reloaded.Collector.RetryNotBeforeAt.Equal(wantRetry) {
		t.Fatalf("configuration reload discarded Retry-After: enabled=%t retry=%v want=%v", enabled, reloaded.Collector.RetryNotBeforeAt, wantRetry)
	}
}

func TestAccessRevocationPurgesSnapshotAndBackup(t *testing.T) {
	directory := t.TempDir()
	configPath := filepath.Join(directory, "tokens-config.json")
	statePath := filepath.Join(directory, "tokens-state.json")
	configData, err := json.Marshal(tokensTestConfig(true))
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(configPath, configData, 0o600); err != nil {
		t.Fatal(err)
	}
	collector := newTokensCollector(configPath, statePath, nil)
	parsed, err := parseTokensProfile([]byte(tokensProfileFixture), "public-user", 90, time.Now().UTC())
	if err != nil {
		t.Fatal(err)
	}
	now := time.Now().UTC()
	collector.state = TokensStateDocument{
		SchemaVersion: tokensStateSchemaVersion, AccountKey: tokensAccountKeyPointer("public-user"),
		Collector:        TokensCollectorState{Status: "available", LastAttemptAt: timePointer(now), LastSuccessAt: timePointer(now), MissingFields: []string{}},
		LastGoodSnapshot: &parsed.Snapshot,
	}
	stateData, err := json.Marshal(collector.state)
	if err != nil {
		t.Fatal(err)
	}
	if err := writeTokensState(statePath, stateData, false); err != nil {
		t.Fatal(err)
	}
	if err := writeTokensState(statePath, stateData, true); err != nil {
		t.Fatal(err)
	}
	server := httptest.NewServer(http.NotFoundHandler())
	defer server.Close()
	collector.endpoint = server.URL + "/api/users/"
	collector.client = server.Client()
	collector.poll(context.Background())
	state, enabled := collector.Snapshot(time.Now())
	if !enabled || state.Collector.Status != "unavailable" || state.LastGoodSnapshot != nil || state.Collector.LastSuccessAt != nil {
		t.Fatalf("revoked profile snapshot remains available: %#v", state)
	}
	if _, err := os.Stat(statePath + "~"); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("revoked profile backup was not removed: %v", err)
	}
	restored, err, recovered := readTokensState(statePath, tokensAccountKey("public-user"))
	if err != nil || recovered || restored.LastGoodSnapshot != nil {
		t.Fatalf("purged state still contains last-good data: state=%#v err=%v recovered=%t", restored, err, recovered)
	}
}

func TestRevocationMarkerPreventsSnapshotResurrectionAfterPurgeErrors(t *testing.T) {
	for _, test := range []struct {
		name       string
		unlinkFail bool
		fsyncFail  bool
	}{
		{name: "unlink failure", unlinkFail: true},
		{name: "directory fsync failure", fsyncFail: true},
	} {
		t.Run(test.name, func(t *testing.T) {
			directory := t.TempDir()
			configPath := filepath.Join(directory, "tokens-config.json")
			statePath := filepath.Join(directory, "tokens-state.json")
			configData, _ := json.Marshal(tokensTestConfig(true))
			if err := os.WriteFile(configPath, configData, 0o600); err != nil {
				t.Fatal(err)
			}
			now := time.Now().UTC()
			parsed, err := parseTokensProfile([]byte(tokensProfileFixture), "public-user", 90, now)
			if err != nil {
				t.Fatal(err)
			}
			old := TokensStateDocument{
				SchemaVersion: tokensStateSchemaVersion, AccountKey: tokensAccountKeyPointer("public-user"),
				Collector:        TokensCollectorState{Status: "available", LastAttemptAt: timePointer(now), LastSuccessAt: timePointer(now), MissingFields: []string{}},
				LastGoodSnapshot: &parsed.Snapshot,
			}
			oldData := mustJSON(t, old)
			if err := writeTokensState(statePath, oldData, false); err != nil {
				t.Fatal(err)
			}
			if err := writeTokensState(statePath, oldData, true); err != nil {
				t.Fatal(err)
			}
			revoked := TokensStateDocument{
				SchemaVersion: tokensStateSchemaVersion, AccountKey: tokensAccountKeyPointer("public-user"),
				Collector: TokensCollectorState{
					Status: "unavailable", LastAttemptAt: timePointer(now),
					LastError: &TokensError{Code: "profile_not_public", OccurredAt: now}, MissingFields: []string{},
				},
			}
			paths, err := openPersistencePaths(statePath, statePath+"~", false)
			if err != nil {
				t.Fatal(err)
			}
			unlink := unix.Unlinkat
			if test.unlinkFail {
				unlink = func(int, string, int) error { return unix.EPERM }
			}
			fsync := unix.Fsync
			if test.fsyncFail {
				fsync = func(int) error { return unix.EIO }
			}
			purgeErr := purgeTokensSnapshotFiles(paths, mustJSON(t, revoked), unlink, fsync)
			paths.close()
			if purgeErr == nil {
				t.Fatal("injected purge failure was not surfaced")
			}
			markerPath := statePath + ".revoked-" + tokensAccountKey("public-user")
			if _, err := os.Stat(markerPath); err != nil {
				t.Fatalf("durable revocation marker missing after purge failure: %v", err)
			}
			// Corrupt the primary to force the normal recovery path to consider
			// the backup that could not be removed.
			if err := os.WriteFile(statePath, []byte("corrupt after revocation"), 0o600); err != nil {
				t.Fatal(err)
			}
			restarted := newTokensCollector(configPath, statePath, nil)
			state, enabled := restarted.Snapshot(now.Add(time.Second))
			if !enabled || state.LastGoodSnapshot != nil || state.Collector.Status != "unavailable" || state.Collector.LastError == nil || state.Collector.LastError.Code != "profile_not_public" {
				t.Fatalf("revoked account snapshot resurfaced after restart: enabled=%t state=%#v", enabled, state)
			}
		})
	}
}

func TestCorruptPrimaryRecoversValidatedMatchingBackupAndRejectsUnknownSchema(t *testing.T) {
	directory := t.TempDir()
	statePath := filepath.Join(directory, "tokens-state.json")
	now := time.Now().UTC()
	parsed, err := parseTokensProfile([]byte(tokensProfileFixture), "public-user", 90, now)
	if err != nil {
		t.Fatal(err)
	}
	state := TokensStateDocument{
		SchemaVersion: tokensStateSchemaVersion, AccountKey: tokensAccountKeyPointer("public-user"),
		Collector:        TokensCollectorState{Status: "available", LastAttemptAt: timePointer(now), LastSuccessAt: timePointer(now), MissingFields: []string{}},
		LastGoodSnapshot: &parsed.Snapshot,
	}
	encoded, err := json.Marshal(state)
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(statePath, []byte("not-json"), 0o600); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(statePath+"~", encoded, 0o600); err != nil {
		t.Fatal(err)
	}
	configPath := filepath.Join(directory, "tokens-config.json")
	configData, _ := json.Marshal(tokensTestConfig(true))
	if err := os.WriteFile(configPath, configData, 0o600); err != nil {
		t.Fatal(err)
	}
	collector := newTokensCollector(configPath, statePath, nil)
	recovered, enabled := collector.Snapshot(now)
	if !enabled || recovered.Collector.Status != "invalid_data" || recovered.Collector.LastError == nil || recovered.Collector.LastError.Code != "snapshot_corrupt" || recovered.LastGoodSnapshot == nil {
		t.Fatalf("validated backup was not restored with corruption evidence: %#v", recovered)
	}
	if _, err := os.Stat(statePath + ".corrupt"); err != nil {
		t.Fatalf("corrupt primary was not quarantined: %v", err)
	}
	state.SchemaVersion = tokensStateSchemaVersion + 1
	unknownVersion, _ := json.Marshal(state)
	if _, err := decodeTokensState(unknownVersion); err == nil || err.Error() != "unsupported tokens state schema" {
		t.Fatalf("unknown persisted schema version did not fail closed: %v", err)
	}
	if err := os.WriteFile(statePath, unknownVersion, 0o600); err != nil {
		t.Fatal(err)
	}
	unknownSchemaCollector := newTokensCollector(configPath, statePath, nil)
	unknownSchemaState, enabled := unknownSchemaCollector.Snapshot(now)
	if !enabled || unknownSchemaState.Collector.Status != "invalid_data" || unknownSchemaState.Collector.LastError == nil || unknownSchemaState.Collector.LastError.Code != "unsupported_schema" {
		t.Fatalf("unknown schema did not produce a specific fail-closed diagnosis: %#v", unknownSchemaState)
	}
}

func TestTransientRetryBackoffIsBoundedAndExponential(t *testing.T) {
	for _, test := range []struct{ streak, interval, want int }{
		{1, 600, 600}, {2, 600, 1200}, {3, 600, 2400}, {10, 600, 86400}, {0, 600, 600},
	} {
		if got := boundedRetrySeconds(test.streak, test.interval); got != test.want {
			t.Errorf("boundedRetrySeconds(%d,%d)=%d, want %d", test.streak, test.interval, got, test.want)
		}
	}
}

func TestPersistedTokensStateRequiresEveryContractField(t *testing.T) {
	state := TokensStateDocument{SchemaVersion: tokensStateSchemaVersion, Collector: TokensCollectorState{Status: "initial", MissingFields: []string{}}}
	encoded, err := json.Marshal(state)
	if err != nil {
		t.Fatal(err)
	}
	var document map[string]any
	if err := json.Unmarshal(encoded, &document); err != nil {
		t.Fatal(err)
	}
	delete(document, "account_key")
	withoutAccountKey, _ := json.Marshal(document)
	if _, err := decodeTokensState(withoutAccountKey); err == nil {
		t.Fatal("state missing account_key was accepted")
	}
	document["account_key"] = nil
	delete(document, "schema_version")
	withoutSchemaVersion, _ := json.Marshal(document)
	if _, err := decodeTokensState(withoutSchemaVersion); err == nil {
		t.Fatal("state missing schema_version was accepted")
	}
	document["schema_version"] = float64(tokensStateSchemaVersion)
	collector := document["collector"].(map[string]any)
	collector["retry_streak"] = float64(0)
	collector["rate_limit_streak"] = float64(0)
	document["schema_version"] = float64(tokensStateSchemaVersion)
	delete(collector, "retry_streak")
	withoutRetryStreak, _ := json.Marshal(document)
	if _, err := decodeTokensState(withoutRetryStreak); err == nil {
		t.Fatal("state missing retry_streak was accepted")
	}
}

func TestGlobalTokensRoutesAreDisabledByDefaultAndReadOnlyWhenEnabled(t *testing.T) {
	app := newTestApp(t, minimalTestConfig())
	router := app.router()
	modules := performRequest(router, http.MethodGet, "/json/global/modules.json", "", "")
	if modules.Code != http.StatusOK || strings.TrimSpace(modules.Body.String()) != `{"modules":[]}` {
		t.Fatalf("disabled discovery must be empty: status=%d body=%q", modules.Code, modules.Body.String())
	}
	if got := performRequest(router, http.MethodGet, "/json/global/tokens.json", "", ""); got.Code != http.StatusNotFound {
		t.Fatalf("disabled data route must be absent: status=%d", got.Code)
	}

	config := tokensTestConfig(true)
	data, err := json.Marshal(config)
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(app.opts.TokensConfigPath, data, 0o600); err != nil {
		t.Fatal(err)
	}
	app.opts.TokensStatePath = filepath.Join(t.TempDir(), "tokens-state.json")
	app.tokens = newTokensCollector(app.opts.TokensConfigPath, app.opts.TokensStatePath, nil)
	upstreamRequests := 0
	upstream := httptest.NewServer(http.HandlerFunc(func(http.ResponseWriter, *http.Request) {
		upstreamRequests++
	}))
	defer upstream.Close()
	app.tokens.endpoint = upstream.URL + "/api/users/"
	app.tokens.client = upstream.Client()
	modules = performRequest(router, http.MethodGet, "/json/global/modules.json", "", "")
	if modules.Code != http.StatusOK || !strings.Contains(modules.Body.String(), `"id":"tokens"`) {
		t.Fatalf("enabled discovery omitted Tokens: status=%d body=%s", modules.Code, modules.Body.String())
	}
	dataResponse := performRequest(router, http.MethodGet, "/json/global/tokens.json", "", "")
	if dataResponse.Code != http.StatusOK || !strings.Contains(dataResponse.Body.String(), `"last_good_snapshot":null`) || dataResponse.Header().Get("Cache-Control") != "no-store" {
		t.Fatalf("enabled route should expose only cached initial state: status=%d body=%s headers=%v", dataResponse.Code, dataResponse.Body.String(), dataResponse.Header())
	}
	if upstreamRequests != 0 {
		t.Fatalf("Dashboard cache read triggered %d upstream requests", upstreamRequests)
	}
}
