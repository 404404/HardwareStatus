package main

import (
	"bytes"
	"context"
	"crypto/tls"
	"crypto/x509"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"mime"
	"net"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"time"

	"golang.org/x/sys/unix"
)

const maxTokensStateBytes = 1 << 20

var errInvalidTokensRevocationMarker = errors.New("invalid tokens revocation marker")

type TokensCollector struct {
	mu           sync.RWMutex
	configPath   string
	statePath    string
	config       TokensConfig
	state        TokensStateDocument
	client       *http.Client
	endpoint     string // Fixed in production; overridden only by package tests.
	logger       *log.Logger
	parentCtx    context.Context
	workerCancel context.CancelFunc
	workerDone   chan struct{}
	now          func() time.Time
}

type tokensPollFailure struct {
	code      string
	retryAt   *time.Time
	retryable bool
	purge     bool
}

func newTokensCollector(configPath, statePath string, logger *log.Logger) *TokensCollector {
	if logger == nil {
		logger = log.New(io.Discard, "", 0)
	}
	collector := &TokensCollector{
		configPath: configPath,
		statePath:  statePath,
		config:     defaultTokensConfig(),
		state:      TokensStateDocument{SchemaVersion: tokensStateSchemaVersion, Collector: TokensCollectorState{Status: "disabled", MissingFields: []string{}}},
		client:     newTokensHTTPClient(15 * time.Second), endpoint: tokensSource + "/api/users/",
		logger: logger, now: time.Now,
	}
	if config, err := readTokensConfig(configPath); err != nil {
		collector.state.Collector = TokensCollectorState{Status: "disabled", LastError: &TokensError{Code: "configuration_invalid", OccurredAt: collector.now().UTC()}, MissingFields: []string{}}
		collector.logger.Printf("tokens module disabled: configuration_invalid")
	} else {
		collector.config = config
	}
	if collector.config.Enabled {
		collector.loadStateForAccount(collector.config.Username)
	}
	return collector
}

func readTokensConfig(path string) (TokensConfig, error) {
	data, err := secureReadBoundedDocument(path, 64<<10)
	if errors.Is(err, os.ErrNotExist) {
		return defaultTokensConfig(), nil
	}
	if err != nil {
		return TokensConfig{}, errors.New("tokens configuration is unavailable")
	}
	return decodeTokensConfig(data)
}

func newTokensHTTPClient(timeout time.Duration) *http.Client {
	transport := &http.Transport{
		Proxy:                 nil,
		DialContext:           (&net.Dialer{Timeout: timeout, KeepAlive: 30 * time.Second}).DialContext,
		TLSClientConfig:       &tls.Config{MinVersion: tls.VersionTLS12},
		TLSHandshakeTimeout:   timeout,
		ResponseHeaderTimeout: timeout,
		DisableCompression:    true,
	}
	return &http.Client{
		Transport:     transport,
		Timeout:       timeout,
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
	}
}

func (collector *TokensCollector) Enabled() bool {
	collector.mu.RLock()
	defer collector.mu.RUnlock()
	return collector.config.Enabled
}

func (collector *TokensCollector) Start(parent context.Context) {
	collector.mu.Lock()
	collector.parentCtx = parent
	if collector.config.Enabled && collector.workerCancel == nil {
		collector.startWorkerLocked()
	}
	collector.mu.Unlock()
}

func (collector *TokensCollector) startWorkerLocked() {
	if collector.parentCtx == nil || collector.workerCancel != nil || !collector.config.Enabled {
		return
	}
	ctx, cancel := context.WithCancel(collector.parentCtx)
	done := make(chan struct{})
	collector.workerCancel, collector.workerDone = cancel, done
	go func() {
		defer close(done)
		collector.run(ctx)
	}()
}

func (collector *TokensCollector) Stop() {
	collector.mu.Lock()
	cancel, done := collector.workerCancel, collector.workerDone
	collector.mu.Unlock()
	if cancel != nil {
		cancel()
	}
	if done != nil {
		<-done
	}
	collector.mu.Lock()
	if collector.workerDone == done {
		collector.workerCancel, collector.workerDone = nil, nil
	}
	collector.mu.Unlock()
}

func (collector *TokensCollector) Reload(parent context.Context) {
	config, err := readTokensConfig(collector.configPath)
	collector.Stop()
	collector.mu.Lock()
	collector.parentCtx = parent
	if err != nil {
		collector.config = defaultTokensConfig()
		collector.state.Collector = TokensCollectorState{Status: "disabled", LastError: &TokensError{Code: "configuration_invalid", OccurredAt: collector.now().UTC()}, MissingFields: []string{}}
		collector.mu.Unlock()
		collector.logger.Printf("tokens module disabled: configuration_invalid")
		return
	}
	oldUsername := collector.config.Username
	collector.config = config
	if !config.Enabled {
		collector.state.Collector.Status = "disabled"
		collector.mu.Unlock()
		return
	}
	if !strings.EqualFold(oldUsername, config.Username) ||
		(collector.state.LastGoodSnapshot != nil && !strings.EqualFold(collector.state.LastGoodSnapshot.Account.Username, config.Username)) {
		collector.state = TokensStateDocument{SchemaVersion: tokensStateSchemaVersion, AccountKey: tokensAccountKeyPointer(config.Username), Collector: TokensCollectorState{Status: "initial", MissingFields: []string{}}}
		collector.persistLocked(false)
	} else {
		collector.loadStateForAccountLocked(config.Username)
	}
	collector.startWorkerLocked()
	collector.mu.Unlock()
}

func (collector *TokensCollector) Snapshot(now time.Time) (TokensStateDocument, bool) {
	collector.mu.RLock()
	defer collector.mu.RUnlock()
	if !collector.config.Enabled {
		return TokensStateDocument{}, false
	}
	state := cloneTokensState(collector.state)
	if state.LastGoodSnapshot != nil && state.Collector.LastSuccessAt != nil &&
		now.Sub(*state.Collector.LastSuccessAt) > time.Duration(collector.config.StaleThresholdSeconds)*time.Second {
		state.Collector.Status = "stale"
		state.LastGoodSnapshot = nil
	}
	return state, true
}

func (collector *TokensCollector) Config() TokensConfig {
	collector.mu.RLock()
	defer collector.mu.RUnlock()
	return collector.config
}

func cloneTokensState(state TokensStateDocument) TokensStateDocument {
	data, _ := json.Marshal(state)
	var clone TokensStateDocument
	_ = json.Unmarshal(data, &clone)
	return clone
}

func (collector *TokensCollector) run(ctx context.Context) {
	for {
		config := collector.Config()
		if !config.Enabled {
			return
		}
		now := collector.now()
		state, _ := collector.Snapshot(now)
		wait := tokensRetryWait(state.Collector.RetryNotBeforeAt, now)
		if wait > 0 {
			timer := time.NewTimer(wait)
			select {
			case <-ctx.Done():
				timer.Stop()
				return
			case <-timer.C:
			}
		}
		collector.poll(ctx)
		config = collector.Config()
		next := time.NewTimer(time.Duration(config.CollectionIntervalSeconds) * time.Second)
		select {
		case <-ctx.Done():
			next.Stop()
			return
		case <-next.C:
		}
	}
}

func tokensRetryWait(retryAt *time.Time, now time.Time) time.Duration {
	if retryAt == nil || !retryAt.After(now) {
		return 0
	}
	return retryAt.Sub(now)
}

func (collector *TokensCollector) poll(ctx context.Context) {
	config := collector.Config()
	var result tokensParseResult
	var failure *tokensPollFailure
	for attempt := 0; attempt < 3; attempt++ {
		attemptAt := collector.now().UTC()
		collector.mu.Lock()
		collector.state.Collector.LastAttemptAt = &attemptAt
		collector.persistLocked(true)
		collector.mu.Unlock()

		result, failure = collector.fetchOnce(ctx, config, attemptAt)
		if failure == nil {
			break
		}
		if failure.purge {
			collector.mu.Lock()
			collector.state.LastGoodSnapshot = nil
			collector.state.Collector.LastSuccessAt = nil
			collector.state.Collector.UpstreamUpdatedAt = nil
			collector.state.Collector.UpstreamLastSubmissionAt = nil
			collector.state.Collector.UpstreamIsStale = nil
			collector.state.Collector.RetryNotBeforeAt = nil
			collector.state.Collector.RetryStreak = 0
			collector.state.Collector.RateLimitStreak = 0
			collector.state.Collector.Status = "unavailable"
			collector.state.Collector.LastError = &TokensError{Code: failure.code, OccurredAt: collector.now().UTC()}
			collector.state.Collector.MissingFields = []string{}
			if err := collector.purgeSnapshotFilesLocked(); err != nil {
				collector.logger.Printf("tokens snapshot purge incomplete: revocation_marker_retained_or_write_failed")
			}
			collector.persistLocked(false)
			collector.mu.Unlock()
			return
		}
		if failure.code == "rate_limited" {
			collector.mu.Lock()
			collector.state.Collector.RetryStreak = 0
			collector.state.Collector.RateLimitStreak = min(collector.state.Collector.RateLimitStreak+1, 32)
			if failure.retryAt == nil {
				seconds := boundedRateLimitFallback(collector.state.Collector.RateLimitStreak, config.CollectionIntervalSeconds)
				retry := collector.now().UTC().Add(time.Duration(seconds) * time.Second)
				failure.retryAt = &retry
			}
			collector.state.Collector.RetryNotBeforeAt = failure.retryAt
			collector.recordFailureLocked(failure)
			collector.mu.Unlock()
			return
		}
		if failure.retryable && attempt < 2 {
			delay := time.Duration(attempt+1) * time.Second
			timer := time.NewTimer(delay)
			select {
			case <-ctx.Done():
				timer.Stop()
				return
			case <-timer.C:
			}
			continue
		}
		collector.mu.Lock()
		if failure.retryable {
			collector.state.Collector.RetryStreak = min(collector.state.Collector.RetryStreak+1, 32)
			delay := boundedRetrySeconds(collector.state.Collector.RetryStreak, config.CollectionIntervalSeconds)
			retry := collector.now().UTC().Add(time.Duration(delay) * time.Second)
			failure.retryAt = &retry
		} else {
			collector.state.Collector.RetryStreak = 0
		}
		collector.recordFailureLocked(failure)
		collector.mu.Unlock()
		return
	}
	if failure != nil {
		return
	}
	collector.mu.Lock()
	collector.state.LastGoodSnapshot = &result.Snapshot
	collector.state.Collector.LastSuccessAt = timePointer(collector.now())
	collector.state.Collector.RetryNotBeforeAt = nil
	collector.state.Collector.UpstreamUpdatedAt = result.Snapshot.UpstreamUpdatedAt
	collector.state.Collector.UpstreamLastSubmissionAt = result.Snapshot.UpstreamLastSubmissionAt
	collector.state.Collector.UpstreamIsStale = result.Snapshot.UpstreamIsStale
	collector.state.Collector.RateLimitStreak = 0
	collector.state.Collector.RetryStreak = 0
	collector.state.Collector.MissingFields = append([]string{}, result.MissingFields...)
	if len(result.MissingFields) > 0 {
		collector.state.Collector.Status = "partial"
		collector.state.Collector.LastError = &TokensError{Code: "partial_data", OccurredAt: collector.now().UTC()}
	} else {
		collector.state.Collector.Status = "available"
		collector.state.Collector.LastError = nil
	}
	if collector.persistLocked(true) {
		if err := clearTokensRevocationMarker(collector.statePath, collector.state.AccountKey, collector.persistedStateBytesLocked()); err != nil {
			collector.logger.Printf("tokens revocation marker cleanup deferred: write_error")
		}
	}
	collector.mu.Unlock()
}

func boundedRateLimitFallback(streak, interval int) int {
	shift := min(max(streak-1, 0), 5)
	delay := interval * (1 << shift)
	return min(max(delay, interval), 86400)
}

func boundedRetrySeconds(streak, interval int) int {
	delay := max(interval, 1)
	for step := 1; step < streak && delay < 86400; step++ {
		if delay > 43200 {
			return 86400
		}
		delay *= 2
	}
	return min(delay, 86400)
}

func (collector *TokensCollector) recordFailureLocked(failure *tokensPollFailure) {
	collector.state.Collector.Status = "unavailable"
	if failure.code == "invalid_response" || failure.code == "response_too_large" {
		collector.state.Collector.Status = "invalid_data"
	}
	collector.state.Collector.LastError = &TokensError{Code: failure.code, OccurredAt: collector.now().UTC()}
	collector.state.Collector.RetryNotBeforeAt = failure.retryAt
	collector.persistLocked(true)
}

func (collector *TokensCollector) fetchOnce(ctx context.Context, config TokensConfig, collectedAt time.Time) (tokensParseResult, *tokensPollFailure) {
	endpoint := collector.endpoint + url.PathEscape(config.Username)
	target, parseErr := url.Parse(endpoint)
	if parseErr != nil {
		return tokensParseResult{}, &tokensPollFailure{code: "invalid_response"}
	}
	query := target.Query()
	query.Set("period", "all")
	target.RawQuery = query.Encode()
	requestContext, cancel := context.WithTimeout(ctx, time.Duration(config.TimeoutSeconds)*time.Second)
	defer cancel()
	request, err := http.NewRequestWithContext(requestContext, http.MethodGet, target.String(), nil)
	if err != nil {
		return tokensParseResult{}, &tokensPollFailure{code: "invalid_response"}
	}
	request.Header.Set("Accept", "application/json")
	response, err := collector.client.Do(request)
	if err != nil {
		if ctx.Err() != nil {
			return tokensParseResult{}, &tokensPollFailure{code: "upstream_unavailable"}
		}
		if isTokensTLSFailure(err) {
			return tokensParseResult{}, &tokensPollFailure{code: "tls_failure"}
		}
		return tokensParseResult{}, &tokensPollFailure{code: "upstream_unavailable", retryable: true}
	}
	defer response.Body.Close()
	switch response.StatusCode {
	case http.StatusUnauthorized, http.StatusForbidden:
		return tokensParseResult{}, &tokensPollFailure{code: "access_denied", purge: true}
	case http.StatusNotFound:
		return tokensParseResult{}, &tokensPollFailure{code: "user_not_found", purge: true}
	case http.StatusTooManyRequests:
		retryAt := parseRetryAfter(response.Header.Get("Retry-After"), collector.now())
		return tokensParseResult{}, &tokensPollFailure{code: "rate_limited", retryAt: retryAt}
	case http.StatusOK:
	case http.StatusInternalServerError, http.StatusBadGateway, http.StatusServiceUnavailable, http.StatusGatewayTimeout:
		return tokensParseResult{}, &tokensPollFailure{code: "upstream_unavailable", retryable: true}
	default:
		if response.StatusCode >= 500 {
			return tokensParseResult{}, &tokensPollFailure{code: "upstream_unavailable", retryable: true}
		}
		return tokensParseResult{}, &tokensPollFailure{code: "invalid_response"}
	}
	mediaType, _, _ := mime.ParseMediaType(response.Header.Get("Content-Type"))
	if mediaType != "application/json" {
		return tokensParseResult{}, &tokensPollFailure{code: "invalid_response"}
	}
	body, err := io.ReadAll(io.LimitReader(response.Body, tokensBodyLimit+1))
	if err != nil {
		return tokensParseResult{}, &tokensPollFailure{code: "upstream_unavailable", retryable: true}
	}
	if len(body) > tokensBodyLimit {
		return tokensParseResult{}, &tokensPollFailure{code: "response_too_large"}
	}
	result, err := parseTokensProfile(body, config.Username, config.HistoryWindowDays, collectedAt)
	if err != nil {
		return tokensParseResult{}, &tokensPollFailure{code: "invalid_response"}
	}
	if result.Private {
		return tokensParseResult{}, &tokensPollFailure{code: "profile_not_public", purge: true}
	}
	return result, nil
}

func isTokensTLSFailure(err error) bool {
	var unknownAuthority x509.UnknownAuthorityError
	var hostname x509.HostnameError
	var invalidCert x509.CertificateInvalidError
	var verification *tls.CertificateVerificationError
	var record tls.RecordHeaderError
	if errors.As(err, &unknownAuthority) || errors.As(err, &hostname) || errors.As(err, &invalidCert) || errors.As(err, &verification) || errors.As(err, &record) {
		return true
	}
	var urlErr *url.Error
	if errors.As(err, &urlErr) && urlErr.Err != nil {
		return isTokensTLSFailure(urlErr.Err)
	}
	return false
}

func parseRetryAfter(value string, now time.Time) *time.Time {
	value = strings.TrimSpace(value)
	if seconds, err := strconv.ParseInt(value, 10, 64); err == nil && seconds >= 0 {
		maxRFC3339Unix := int64(253402300799) // 9999-12-31T23:59:59Z, the JSON date-time upper bound.
		nowSeconds := now.UTC().Unix()
		if seconds > maxRFC3339Unix-nowSeconds {
			retry := time.Date(9999, time.December, 31, 23, 59, 59, 0, time.UTC)
			return &retry
		}
		retry := time.Unix(nowSeconds+seconds, int64(now.UTC().Nanosecond())).UTC()
		return &retry
	}
	if parsed, err := http.ParseTime(value); err == nil {
		parsed = parsed.UTC()
		if parsed.Before(now) {
			parsed = now.UTC()
		}
		return &parsed
	}
	return nil
}

func timePointer(value time.Time) *time.Time { value = value.UTC(); return &value }

func (collector *TokensCollector) loadStateForAccount(username string) {
	collector.mu.Lock()
	defer collector.mu.Unlock()
	collector.loadStateForAccountLocked(username)
}

func (collector *TokensCollector) loadStateForAccountLocked(username string) {
	state, err, recovered := readTokensState(collector.statePath, tokensAccountKey(username))
	if err != nil && !errors.Is(err, os.ErrNotExist) {
		errorCode := "snapshot_corrupt"
		if errors.Is(err, errUnsupportedTokensSchema) {
			errorCode = "unsupported_schema"
		}
		accountKey := tokensAccountKeyPointer(username)
		if recovered && state.AccountKey != nil && *state.AccountKey == *accountKey {
			collector.state = state
			collector.state.Collector.Status = "invalid_data"
			collector.state.Collector.LastAttemptAt = timePointer(collector.now())
			collector.state.Collector.LastError = &TokensError{Code: errorCode, OccurredAt: collector.now().UTC()}
			collector.state.Collector.MissingFields = []string{}
		} else {
			collector.state = TokensStateDocument{
				SchemaVersion: tokensStateSchemaVersion,
				AccountKey:    accountKey,
				Collector: TokensCollectorState{
					Status: "invalid_data", LastAttemptAt: timePointer(collector.now()),
					LastError: &TokensError{Code: errorCode, OccurredAt: collector.now().UTC()}, MissingFields: []string{},
				},
			}
		}
		return
	}
	accountKey := tokensAccountKeyPointer(username)
	if err == nil && state.AccountKey != nil && *state.AccountKey == *accountKey {
		collector.state = state
		return
	}
	collector.state = TokensStateDocument{SchemaVersion: tokensStateSchemaVersion, AccountKey: accountKey, Collector: TokensCollectorState{Status: "initial", MissingFields: []string{}}}
}

func readTokensState(path, accountKey string) (TokensStateDocument, error, bool) {
	paths, err := openPersistencePaths(path, path+"~", false)
	if err != nil {
		return TokensStateDocument{}, err, false
	}
	defer paths.close()
	if !tokensAccountKeyPattern.MatchString(accountKey) {
		return TokensStateDocument{}, errInvalidTokensRevocationMarker, false
	}
	markerName := tokensRevocationMarkerName(paths.primaryName, accountKey)
	marker, markerErr := paths.readBounded(markerName, maxTokensStateBytes)
	if markerErr == nil {
		state, decodeErr := decodeTokensState(marker)
		if decodeErr != nil || state.AccountKey == nil || *state.AccountKey != accountKey || !isTokensRevokedState(state) {
			return TokensStateDocument{}, errInvalidTokensRevocationMarker, false
		}
		return state, nil, false
	}
	if !errors.Is(markerErr, os.ErrNotExist) {
		return TokensStateDocument{}, errInvalidTokensRevocationMarker, false
	}
	primary, primaryErr := paths.readBounded(paths.primaryName, maxTokensStateBytes)
	if primaryErr == nil {
		state, decodeErr := decodeTokensState(primary)
		if decodeErr == nil {
			return state, nil, false
		}
		quarantineTokensFile(paths, paths.primaryName)
		primaryErr = decodeErr
	}
	backup, backupErr := paths.readBounded(paths.backupName, maxTokensStateBytes)
	if backupErr == nil {
		if state, decodeErr := decodeTokensState(backup); decodeErr == nil {
			return state, primaryErr, true
		}
	}
	if errors.Is(primaryErr, os.ErrNotExist) && errors.Is(backupErr, os.ErrNotExist) {
		return TokensStateDocument{}, os.ErrNotExist, false
	}
	return TokensStateDocument{}, primaryErr, false
}

func decodeTokensState(data []byte) (TokensStateDocument, error) {
	if err := validateTokensStateFieldPresence(data); err != nil {
		return TokensStateDocument{}, err
	}
	var state TokensStateDocument
	decoder := json.NewDecoder(bytes.NewReader(data))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&state); err != nil {
		return TokensStateDocument{}, err
	}
	if err := decoder.Decode(new(any)); !errors.Is(err, io.EOF) {
		return TokensStateDocument{}, errors.New("invalid tokens state")
	}
	if err := validateTokensState(&state); err != nil {
		return TokensStateDocument{}, err
	}
	return state, nil
}

func validateTokensStateFieldPresence(data []byte) error {
	var envelope map[string]json.RawMessage
	if err := json.Unmarshal(data, &envelope); err != nil {
		return errors.New("invalid tokens state")
	}
	for _, field := range []string{"schema_version", "account_key", "collector", "last_good_snapshot"} {
		if _, ok := envelope[field]; !ok {
			return errors.New("invalid tokens state")
		}
	}
	var collector map[string]json.RawMessage
	if err := json.Unmarshal(envelope["collector"], &collector); err != nil {
		return errors.New("invalid tokens state")
	}
	for _, field := range []string{
		"status", "last_attempt_at", "last_success_at", "retry_not_before_at",
		"upstream_updated_at", "upstream_last_submission_at", "upstream_is_stale",
		"last_error", "missing_fields", "retry_streak", "rate_limit_streak",
	} {
		if _, ok := collector[field]; !ok {
			return errors.New("invalid tokens state")
		}
	}
	return nil
}

func quarantineTokensFile(paths *openedPersistencePaths, name string) {
	if name != paths.primaryName {
		return
	}
	quarantine := name + ".corrupt"
	var target unix.Stat_t
	if err := unix.Fstatat(paths.directoryFD, quarantine, &target, unix.AT_SYMLINK_NOFOLLOW); err == nil {
		return
	}
	if err := unix.Renameat(paths.directoryFD, name, paths.directoryFD, quarantine); err == nil {
		_ = unix.Fsync(paths.directoryFD)
	}
}

func (collector *TokensCollector) persistLocked(keepBackup bool) bool {
	collector.state.SchemaVersion = tokensStateSchemaVersion
	if collector.state.Collector.MissingFields == nil {
		collector.state.Collector.MissingFields = []string{}
	}
	if validateTokensState(&collector.state) != nil {
		collector.logger.Printf("tokens state persistence skipped: invalid_state")
		return false
	}
	data, err := json.MarshalIndent(collector.state, "", "\t")
	if err != nil || len(data) > maxTokensStateBytes {
		collector.logger.Printf("tokens state persistence skipped: serialization_error")
		return false
	}
	if err := writeTokensState(collector.statePath, data, keepBackup); err != nil {
		collector.logger.Printf("tokens state persistence failed: write_error")
		return false
	}
	return true
}

func (collector *TokensCollector) persistedStateBytesLocked() []byte {
	if validateTokensState(&collector.state) != nil {
		return nil
	}
	data, err := json.MarshalIndent(collector.state, "", "\t")
	if err != nil || len(data) > maxTokensStateBytes {
		return nil
	}
	return data
}

func writeTokensState(path string, data []byte, keepBackup bool) error {
	paths, err := openPersistencePaths(path, path+"~", true)
	if err != nil {
		return err
	}
	defer paths.close()
	if keepBackup {
		if previous, readErr := paths.readBounded(paths.primaryName, maxTokensStateBytes); readErr == nil {
			if _, decodeErr := decodeTokensState(previous); decodeErr == nil {
				if err := paths.atomicWrite(paths.backupName, previous, 0o600); err != nil {
					return err
				}
			}
		}
	}
	return paths.atomicWrite(paths.primaryName, data, 0o600)
}

func tokensRevocationMarkerName(primaryName, accountKey string) string {
	return primaryName + ".revoked-" + accountKey
}

func (collector *TokensCollector) purgeSnapshotFilesLocked() error {
	if collector.state.AccountKey == nil || !tokensAccountKeyPattern.MatchString(*collector.state.AccountKey) {
		return errInvalidTokensRevocationMarker
	}
	data := collector.persistedStateBytesLocked()
	if len(data) == 0 {
		return errors.New("tokens revocation state is invalid")
	}
	paths, err := openPersistencePaths(collector.statePath, collector.statePath+"~", false)
	if err != nil {
		return err
	}
	defer paths.close()
	return purgeTokensSnapshotFiles(paths, data, unix.Unlinkat, unix.Fsync)
}

func purgeTokensSnapshotFiles(
	paths *openedPersistencePaths,
	stateData []byte,
	unlink func(int, string, int) error,
	fsync func(int) error,
) error {
	state, err := decodeTokensState(stateData)
	if err != nil || state.AccountKey == nil || !isTokensRevokedState(state) {
		return errInvalidTokensRevocationMarker
	}
	markerName := tokensRevocationMarkerName(paths.primaryName, *state.AccountKey)
	if _, err := paths.validateEntry(markerName); err != nil {
		return err
	}
	if err := paths.atomicWrite(markerName, stateData, 0o600); err != nil {
		return err
	}
	for _, name := range []string{paths.primaryName, paths.backupName, paths.primaryName + ".corrupt"} {
		info, err := paths.validateEntry(name)
		if err != nil {
			return err
		}
		if info != nil {
			if err := unlink(paths.directoryFD, name, 0); err != nil && !errors.Is(err, unix.ENOENT) {
				return err
			}
		}
	}
	return fsync(paths.directoryFD)
}

func clearTokensRevocationMarker(path string, accountKey *string, stateData []byte) error {
	if accountKey == nil || !tokensAccountKeyPattern.MatchString(*accountKey) || len(stateData) == 0 {
		return nil
	}
	paths, err := openPersistencePaths(path, path+"~", true)
	if err != nil {
		return err
	}
	defer paths.close()
	markerName := tokensRevocationMarkerName(paths.primaryName, *accountKey)
	marker, err := paths.readBounded(markerName, maxTokensStateBytes)
	if errors.Is(err, os.ErrNotExist) {
		return nil
	}
	if err != nil {
		return errInvalidTokensRevocationMarker
	}
	state, err := decodeTokensState(marker)
	if err != nil || state.AccountKey == nil || *state.AccountKey != *accountKey || !isTokensRevokedState(state) {
		return errInvalidTokensRevocationMarker
	}
	fresh, err := decodeTokensState(stateData)
	if err != nil || fresh.AccountKey == nil || *fresh.AccountKey != *accountKey || fresh.LastGoodSnapshot == nil {
		return errors.New("new tokens state is invalid")
	}
	// Replace the backup with the fresh post-revocation state before removing
	// the marker. A crash at any point therefore cannot resurrect the revoked
	// snapshot from the prior backup.
	if err := paths.atomicWrite(paths.backupName, stateData, 0o600); err != nil {
		return err
	}
	if err := unix.Unlinkat(paths.directoryFD, markerName, 0); err != nil && !errors.Is(err, unix.ENOENT) {
		return err
	}
	return unix.Fsync(paths.directoryFD)
}

func isTokensRevokedState(state TokensStateDocument) bool {
	if state.LastGoodSnapshot != nil || state.Collector.Status != "unavailable" || state.Collector.LastError == nil {
		return false
	}
	switch state.Collector.LastError.Code {
	case "access_denied", "profile_not_public", "user_not_found":
		return true
	default:
		return false
	}
}

func (collector *TokensCollector) String() string {
	collector.mu.RLock()
	defer collector.mu.RUnlock()
	return fmt.Sprintf("tokens(enabled=%t)", collector.config.Enabled)
}

func tokensDateCutoff(end string, days int) (string, error) {
	date, err := time.Parse("2006-01-02", end)
	if err != nil {
		return "", err
	}
	return date.AddDate(0, 0, -(days - 1)).Format("2006-01-02"), nil
}

func tokensStatePaths(configPath, statePath string) (string, string, error) {
	if configPath == "" || statePath == "" || filepath.Clean(configPath) != configPath || filepath.Clean(statePath) != statePath || !filepath.IsAbs(configPath) || !filepath.IsAbs(statePath) {
		return "", "", errors.New("tokens path is invalid")
	}
	return configPath, statePath, nil
}
