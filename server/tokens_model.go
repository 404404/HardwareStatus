package main

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math"
	"regexp"
	"sort"
	"strings"
	"time"
	"unicode"
	"unicode/utf8"
)

const (
	tokensStateSchemaVersion = 1
	tokensSource             = "https://tokens.ci"
	tokensBodyLimit          = 512 << 10
	tokensMaxDailyRecords    = 90
	tokensMaxDailyClients    = 64
	tokensMaxModelsPerClient = 128
	tokensMaxMissingFields   = 32
	tokensMaxSafeInteger     = int64(9007199254740991)
)

var errUnsupportedTokensSchema = errors.New("unsupported tokens state schema")

var tokensUsernamePattern = regexp.MustCompile(`^[A-Za-z0-9](?:[A-Za-z0-9._-]{0,62}[A-Za-z0-9_-])?$`)
var tokensAccountKeyPattern = regexp.MustCompile(`^[a-f0-9]{64}$`)
var tokensMissingFieldPattern = regexp.MustCompile(`^/(updatedAt|submissionFreshness/(lastUpdated|isStale)|stats/(totalTokens|totalCost|inputTokens|outputTokens|cacheReadTokens|cacheWriteTokens|reasoningTokens)|user/rank|contributions/[0-9]+/(totals/(tokens|cost)|tokenBreakdown/(input|output|cacheRead|cacheWrite|reasoning)|clients|clients/[0-9]+/models/[0-9]+/(tokens|cost)))$`)

type TokensConfig struct {
	Enabled                   bool                `json:"enabled"`
	Username                  string              `json:"username"`
	AuthMode                  string              `json:"auth_mode"`
	CollectionIntervalSeconds int                 `json:"collection_interval_seconds"`
	TimeoutSeconds            int                 `json:"timeout_seconds"`
	StaleThresholdSeconds     int                 `json:"stale_threshold_seconds"`
	HistoryWindowDays         int                 `json:"history_window_days"`
	DisplayOptions            TokensDisplayConfig `json:"display_options"`
}

type TokensDisplayConfig struct {
	ShowCostEstimates      bool `json:"show_cost_estimates"`
	ShowRank               bool `json:"show_rank"`
	ShowModelDistribution  bool `json:"show_model_distribution"`
	ShowClientDistribution bool `json:"show_client_distribution"`
	ShowDailyTrend         bool `json:"show_daily_trend"`
}

func defaultTokensConfig() TokensConfig {
	return TokensConfig{
		AuthMode:                  "public",
		CollectionIntervalSeconds: 600,
		TimeoutSeconds:            15,
		StaleThresholdSeconds:     1800,
		HistoryWindowDays:         90,
		DisplayOptions: TokensDisplayConfig{
			ShowCostEstimates: true, ShowRank: true,
			ShowModelDistribution: true, ShowClientDistribution: true,
			ShowDailyTrend: true,
		},
	}
}

func decodeTokensConfig(data []byte) (TokensConfig, error) {
	config := defaultTokensConfig()
	decoder := json.NewDecoder(bytes.NewReader(data))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&config); err != nil {
		return TokensConfig{}, errors.New("tokens configuration is invalid")
	}
	if err := decoder.Decode(new(any)); !errors.Is(err, io.EOF) {
		return TokensConfig{}, errors.New("tokens configuration is invalid")
	}
	if config.AuthMode == "" {
		config.AuthMode = "public"
	}
	if err := validateTokensConfig(config); err != nil {
		return TokensConfig{}, err
	}
	return config, nil
}

func validateTokensConfig(config TokensConfig) error {
	if config.AuthMode == "" {
		config.AuthMode = "public"
	}
	if config.AuthMode != "public" ||
		config.CollectionIntervalSeconds < 300 || config.CollectionIntervalSeconds > 86400 ||
		config.TimeoutSeconds < 2 || config.TimeoutSeconds > 15 ||
		config.StaleThresholdSeconds < config.CollectionIntervalSeconds || config.StaleThresholdSeconds > 604800 ||
		(config.HistoryWindowDays != 7 && config.HistoryWindowDays != 30 && config.HistoryWindowDays != 90) {
		return errors.New("tokens configuration is invalid")
	}
	if config.Enabled && !tokensUsernamePattern.MatchString(config.Username) {
		return errors.New("tokens configuration is invalid")
	}
	if !config.Enabled && config.Username != "" && !tokensUsernamePattern.MatchString(config.Username) {
		return errors.New("tokens configuration is invalid")
	}
	return nil
}

type TokensCollectorState struct {
	Status                   string       `json:"status"`
	LastAttemptAt            *time.Time   `json:"last_attempt_at"`
	LastSuccessAt            *time.Time   `json:"last_success_at"`
	RetryNotBeforeAt         *time.Time   `json:"retry_not_before_at"`
	UpstreamUpdatedAt        *time.Time   `json:"upstream_updated_at"`
	UpstreamLastSubmissionAt *time.Time   `json:"upstream_last_submission_at"`
	UpstreamIsStale          *bool        `json:"upstream_is_stale"`
	LastError                *TokensError `json:"last_error"`
	MissingFields            []string     `json:"missing_fields"`
	RetryStreak              int          `json:"retry_streak"`
	RateLimitStreak          int          `json:"rate_limit_streak"`
}

type TokensError struct {
	Code       string    `json:"code"`
	OccurredAt time.Time `json:"occurred_at"`
}

type TokensStateDocument struct {
	SchemaVersion    int                  `json:"schema_version"`
	AccountKey       *string              `json:"account_key"`
	Collector        TokensCollectorState `json:"collector"`
	LastGoodSnapshot *TokensSnapshot      `json:"last_good_snapshot"`
}

type TokensSnapshot struct {
	Source                   string              `json:"source"`
	CollectedAt              time.Time           `json:"collected_at"`
	UpstreamUpdatedAt        *time.Time          `json:"upstream_updated_at"`
	UpstreamLastSubmissionAt *time.Time          `json:"upstream_last_submission_at"`
	UpstreamIsStale          *bool               `json:"upstream_is_stale"`
	Account                  TokensAccount       `json:"account"`
	Totals                   TokensUsage         `json:"totals"`
	UpstreamRanges           TokensRanges        `json:"upstream_ranges"`
	HistoryWindowDays        int                 `json:"history_window_days"`
	DailyRecords             []TokensDailyRecord `json:"daily_records"`
}

type TokensAccount struct {
	Username   string `json:"username"`
	Visibility string `json:"visibility"`
	Rank       *int64 `json:"rank"`
}

type TokensUsage struct {
	TotalTokens      *int64   `json:"total_tokens"`
	InputTokens      *int64   `json:"input_tokens"`
	OutputTokens     *int64   `json:"output_tokens"`
	CacheReadTokens  *int64   `json:"cache_read_tokens"`
	CacheWriteTokens *int64   `json:"cache_write_tokens"`
	ReasoningTokens  *int64   `json:"reasoning_tokens"`
	EstimatedCost    *float64 `json:"estimated_cost"`
}

type TokensRanges struct {
	DateRange  TokensDateRange `json:"date_range"`
	ChartRange TokensDateRange `json:"chart_range"`
}

type TokensDateRange struct {
	Start *string `json:"start"`
	End   *string `json:"end"`
}

type TokensDailyRecord struct {
	Date    string              `json:"date"`
	Usage   TokensUsage         `json:"usage"`
	Clients []TokensDailyClient `json:"clients"`
}

type TokensDailyClient struct {
	Client        string             `json:"client"`
	Tokens        *int64             `json:"tokens"`
	EstimatedCost *float64           `json:"estimated_cost"`
	Models        []TokensModelUsage `json:"models"`
}

type TokensModelUsage struct {
	Model         string   `json:"model"`
	Tokens        *int64   `json:"tokens"`
	EstimatedCost *float64 `json:"estimated_cost"`
}

type tokensRawProfile struct {
	Banned              bool                         `json:"banned"`
	User                map[string]json.RawMessage   `json:"user"`
	Stats               map[string]json.RawMessage   `json:"stats"`
	DateRange           map[string]json.RawMessage   `json:"dateRange"`
	ChartRange          map[string]json.RawMessage   `json:"chartRange"`
	UpdatedAt           json.RawMessage              `json:"updatedAt"`
	SubmissionFreshness map[string]json.RawMessage   `json:"submissionFreshness"`
	Contributions       []map[string]json.RawMessage `json:"contributions"`
}

type tokensParseResult struct {
	Snapshot      TokensSnapshot
	MissingFields []string
	Private       bool
}

func parseTokensProfile(body []byte, expectedUsername string, historyDays int, collectedAt time.Time) (tokensParseResult, error) {
	var raw tokensRawProfile
	decoder := json.NewDecoder(bytes.NewReader(body))
	decoder.UseNumber()
	if err := decoder.Decode(&raw); err != nil {
		return tokensParseResult{}, errors.New("invalid tokens profile")
	}
	if err := decoder.Decode(new(any)); !errors.Is(err, io.EOF) {
		return tokensParseResult{}, errors.New("invalid tokens profile")
	}
	if raw.User == nil {
		return tokensParseResult{}, errors.New("invalid tokens profile")
	}
	username, ok := rawString(raw.User, "username")
	if !ok || !tokensUsernamePattern.MatchString(username) || !strings.EqualFold(username, expectedUsername) {
		return tokensParseResult{}, errors.New("invalid tokens profile identity")
	}
	private, present, err := rawBool(raw.User, "isPrivate")
	if err != nil || !present {
		return tokensParseResult{}, errors.New("invalid tokens profile")
	}
	if private || raw.Banned {
		return tokensParseResult{Private: true}, nil
	}
	if raw.Stats == nil || raw.DateRange == nil || raw.ChartRange == nil || raw.Contributions == nil {
		return tokensParseResult{}, errors.New("invalid tokens profile")
	}

	missing := make([]string, 0)
	updatedAtText, updatedAtFound := messageString(raw.UpdatedAt)
	var updatedAt *time.Time
	missingUpdated := !updatedAtFound
	if updatedAtFound {
		parsed, parseErr := time.Parse(time.RFC3339Nano, updatedAtText)
		if parseErr != nil {
			return tokensParseResult{}, errors.New("invalid tokens profile")
		}
		parsed = parsed.UTC()
		updatedAt = &parsed
	}
	if missingUpdated {
		missing = appendMissing(missing, "/updatedAt")
	}
	lastSubmission, missingSubmission, err := rawTime(raw.SubmissionFreshness, "lastUpdated")
	if err != nil {
		return tokensParseResult{}, errors.New("invalid tokens profile")
	}
	if missingSubmission {
		missing = appendMissing(missing, "/submissionFreshness/lastUpdated")
	}
	upstreamStale, stalePresent, err := rawBool(raw.SubmissionFreshness, "isStale")
	if err != nil {
		return tokensParseResult{}, errors.New("invalid tokens profile")
	}
	var stalePtr *bool
	if stalePresent {
		stalePtr = &upstreamStale
	} else {
		missing = appendMissing(missing, "/submissionFreshness/isStale")
	}

	dateRange, err := parseDateRange(raw.DateRange)
	if err != nil {
		return tokensParseResult{}, err
	}
	chartRange, err := parseDateRange(raw.ChartRange)
	if err != nil {
		return tokensParseResult{}, err
	}
	if !validTokensDateRange(chartRange, false) {
		return tokensParseResult{}, errors.New("invalid tokens profile chart range")
	}

	totals, totalMissing, err := parseUsage(raw.Stats, "stats", true)
	if err != nil {
		return tokensParseResult{}, err
	}
	missing = appendMissingList(missing, totalMissing...)

	rank, rankPresent, err := rawInteger(raw.User, "rank")
	if err != nil {
		return tokensParseResult{}, errors.New("invalid tokens profile")
	}
	var rankPtr *int64
	if rankPresent {
		rankPtr = &rank
	} else {
		missing = appendMissing(missing, "/user/rank")
	}

	chartEnd, _ := time.Parse("2006-01-02", *chartRange.End)
	windowStart := chartEnd.AddDate(0, 0, -(historyDays - 1)).Format("2006-01-02")
	daily := make([]TokensDailyRecord, 0, min(len(raw.Contributions), historyDays))
	seenDates := make(map[string]struct{}, len(raw.Contributions))
	for index, contribution := range raw.Contributions {
		date, ok := rawString(contribution, "date")
		if !ok || !validTokensDate(date) {
			return tokensParseResult{}, errors.New("invalid tokens profile date")
		}
		if _, exists := seenDates[date]; exists {
			return tokensParseResult{}, errors.New("duplicate tokens profile date")
		}
		seenDates[date] = struct{}{}
		if date < windowStart || date > *chartRange.End {
			continue
		}
		if len(daily) >= tokensMaxDailyRecords {
			return tokensParseResult{}, errors.New("tokens history exceeds limit")
		}
		totalsObject, ok := rawObject(contribution, "totals")
		if !ok {
			return tokensParseResult{}, errors.New("invalid tokens profile contribution")
		}
		breakdown, _ := rawObject(contribution, "tokenBreakdown")
		usage, miss, parseErr := parseContributionUsage(totalsObject, breakdown, index)
		if parseErr != nil {
			return tokensParseResult{}, parseErr
		}
		missing = appendMissingList(missing, miss...)
		clientsRaw, clientsPresent := contribution["clients"]
		var clients []map[string]json.RawMessage
		if clientsPresent && string(clientsRaw) != "null" {
			if err := json.Unmarshal(clientsRaw, &clients); err != nil {
				return tokensParseResult{}, errors.New("invalid tokens profile clients")
			}
		} else {
			missing = appendMissing(missing, fmt.Sprintf("/contributions/%d/clients", index))
		}
		if len(clients) > tokensMaxDailyClients {
			return tokensParseResult{}, errors.New("tokens client breakdown exceeds limit")
		}
		dailyClients := make([]TokensDailyClient, 0, len(clients))
		seenClients := make(map[string]struct{}, len(clients))
		for clientIndex, clientRaw := range clients {
			clientName, ok := rawString(clientRaw, "client")
			if !ok || !validTokensLabel(clientName) {
				return tokensParseResult{}, errors.New("invalid tokens client identity")
			}
			if _, exists := seenClients[clientName]; exists {
				return tokensParseResult{}, errors.New("duplicate tokens client identity")
			}
			seenClients[clientName] = struct{}{}
			modelsMap, modelsPresent := rawObject(clientRaw, "models")
			if !modelsPresent {
				return tokensParseResult{}, errors.New("invalid tokens model breakdown")
			}
			if len(modelsMap) > tokensMaxModelsPerClient {
				return tokensParseResult{}, errors.New("tokens model breakdown exceeds limit")
			}
			modelNames := make([]string, 0, len(modelsMap))
			for model := range modelsMap {
				modelNames = append(modelNames, model)
			}
			sort.Strings(modelNames)
			models := make([]TokensModelUsage, 0, len(modelsMap))
			var clientTokens int64
			var clientCost float64
			tokensComplete, costComplete := true, true
			for modelIndex, modelName := range modelNames {
				modelValues, ok := decodeRawObject(modelsMap[modelName])
				if !ok || !validTokensLabel(modelName) {
					return tokensParseResult{}, errors.New("invalid tokens model breakdown")
				}
				modelTokens, tokenPresent, parseErr := rawInteger(modelValues, "tokens")
				if parseErr != nil {
					return tokensParseResult{}, errors.New("invalid tokens model breakdown")
				}
				modelCost, costPresent, parseErr := rawNumber(modelValues, "cost")
				if parseErr != nil {
					return tokensParseResult{}, errors.New("invalid tokens model breakdown")
				}
				models = append(models, TokensModelUsage{Model: modelName, Tokens: intPointerIf(modelTokens, tokenPresent), EstimatedCost: floatPointerIf(modelCost, costPresent)})
				if tokenPresent {
					if modelTokens > tokensMaxSafeInteger-clientTokens {
						return tokensParseResult{}, errors.New("invalid tokens client total")
					}
					clientTokens += modelTokens
				} else {
					tokensComplete = false
					missing = appendMissing(missing, fmt.Sprintf("/contributions/%d/clients/%d/models/%d/tokens", index, clientIndex, modelIndex))
				}
				if costPresent {
					if modelCost > 1_000_000_000-clientCost {
						return tokensParseResult{}, errors.New("invalid tokens client cost total")
					}
					clientCost += modelCost
				} else {
					costComplete = false
					missing = appendMissing(missing, fmt.Sprintf("/contributions/%d/clients/%d/models/%d/cost", index, clientIndex, modelIndex))
				}
			}
			var tokensPtr *int64
			var costPtr *float64
			if tokensComplete {
				tokensPtr = &clientTokens
			}
			if costComplete {
				costPtr = &clientCost
			}
			dailyClients = append(dailyClients, TokensDailyClient{Client: clientName, Tokens: tokensPtr, EstimatedCost: costPtr, Models: models})
		}
		daily = append(daily, TokensDailyRecord{Date: date, Usage: usage, Clients: dailyClients})
	}
	sort.Slice(daily, func(i, j int) bool { return daily[i].Date < daily[j].Date })
	if len(missing) > tokensMaxMissingFields {
		missing = missing[:tokensMaxMissingFields]
	}
	return tokensParseResult{
		Snapshot: TokensSnapshot{
			Source: tokensSource, CollectedAt: collectedAt.UTC(),
			UpstreamUpdatedAt: updatedAt, UpstreamLastSubmissionAt: lastSubmission, UpstreamIsStale: stalePtr,
			Account: TokensAccount{Username: username, Visibility: "public", Rank: rankPtr},
			Totals:  totals, UpstreamRanges: TokensRanges{DateRange: dateRange, ChartRange: chartRange},
			HistoryWindowDays: historyDays, DailyRecords: daily,
		}, MissingFields: missing,
	}, nil
}

func parseUsage(values map[string]json.RawMessage, prefix string, upstream bool) (TokensUsage, []string, error) {
	fields := []struct {
		key, path string
		integer   bool
	}{
		{"totalTokens", "total_tokens", true}, {"inputTokens", "input_tokens", true}, {"outputTokens", "output_tokens", true},
		{"cacheReadTokens", "cache_read_tokens", true}, {"cacheWriteTokens", "cache_write_tokens", true}, {"reasoningTokens", "reasoning_tokens", true}, {"totalCost", "estimated_cost", false},
	}
	result := TokensUsage{}
	missing := make([]string, 0)
	for _, field := range fields {
		path := "/stats/" + field.key
		if !upstream {
			path = prefix
		}
		raw, found := values[field.key]
		if !found || string(raw) == "null" {
			missing = appendMissing(missing, path)
			continue
		}
		if field.integer {
			value, _, err := parseIntegerRaw(raw)
			if err != nil {
				return TokensUsage{}, nil, errors.New("invalid tokens metric")
			}
			pointer := &value
			switch field.path {
			case "total_tokens":
				result.TotalTokens = pointer
			case "input_tokens":
				result.InputTokens = pointer
			case "output_tokens":
				result.OutputTokens = pointer
			case "cache_read_tokens":
				result.CacheReadTokens = pointer
			case "cache_write_tokens":
				result.CacheWriteTokens = pointer
			case "reasoning_tokens":
				result.ReasoningTokens = pointer
			}
		} else {
			value, err := parseNumberRaw(raw)
			if err != nil {
				return TokensUsage{}, nil, errors.New("invalid tokens metric")
			}
			result.EstimatedCost = &value
		}
	}
	return result, missing, nil
}

func parseContributionUsage(totals, breakdown map[string]json.RawMessage, index int) (TokensUsage, []string, error) {
	result := TokensUsage{}
	missing := make([]string, 0)
	fields := []struct {
		source, target string
		integer        bool
	}{
		{"tokens", "total_tokens", true}, {"input", "input_tokens", true}, {"output", "output_tokens", true},
		{"cacheRead", "cache_read_tokens", true}, {"cacheWrite", "cache_write_tokens", true}, {"reasoning", "reasoning_tokens", true}, {"cost", "estimated_cost", false},
	}
	for _, field := range fields {
		values := totals
		pointer := "totals"
		key := field.source
		if field.target != "total_tokens" && field.target != "estimated_cost" {
			values = breakdown
			pointer = "tokenBreakdown"
		}
		path := fmt.Sprintf("/contributions/%d/%s/%s", index, pointer, key)
		raw, found := values[key]
		if !found || string(raw) == "null" {
			missing = appendMissing(missing, path)
			continue
		}
		if field.integer {
			value, _, err := parseIntegerRaw(raw)
			if err != nil {
				return TokensUsage{}, nil, errors.New("invalid tokens daily metric")
			}
			p := &value
			switch field.target {
			case "total_tokens":
				result.TotalTokens = p
			case "input_tokens":
				result.InputTokens = p
			case "output_tokens":
				result.OutputTokens = p
			case "cache_read_tokens":
				result.CacheReadTokens = p
			case "cache_write_tokens":
				result.CacheWriteTokens = p
			case "reasoning_tokens":
				result.ReasoningTokens = p
			}
		} else {
			value, err := parseNumberRaw(raw)
			if err != nil {
				return TokensUsage{}, nil, errors.New("invalid tokens daily metric")
			}
			result.EstimatedCost = &value
		}
	}
	return result, missing, nil
}

func parseDateRange(values map[string]json.RawMessage) (TokensDateRange, error) {
	startRaw, startExists := values["start"]
	endRaw, endExists := values["end"]
	if !startExists || !endExists {
		return TokensDateRange{}, errors.New("invalid tokens profile date range")
	}
	start, okStart := rawString(values, "start")
	end, okEnd := rawString(values, "end")
	if !okStart && !okEnd {
		if string(startRaw) == "null" && string(endRaw) == "null" {
			return TokensDateRange{}, nil
		}
		return TokensDateRange{}, errors.New("invalid tokens profile date range")
	}
	if !okStart || !okEnd || !validTokensDate(start) || !validTokensDate(end) || start > end {
		return TokensDateRange{}, errors.New("invalid tokens profile date range")
	}
	return TokensDateRange{Start: &start, End: &end}, nil
}

func validTokensDate(value string) bool {
	parsed, err := time.Parse("2006-01-02", value)
	return err == nil && parsed.Format("2006-01-02") == value
}

func validTokensLabel(value string) bool {
	if strings.TrimSpace(value) == "" || utf8.RuneCountInString(value) > 128 {
		return false
	}
	return !strings.ContainsFunc(value, unicode.IsControl)
}

func tokensAccountKey(username string) string {
	sum := sha256.Sum256([]byte(tokensSource + "\x00" + strings.ToLower(username)))
	return hex.EncodeToString(sum[:])
}

func tokensAccountKeyPointer(username string) *string {
	key := tokensAccountKey(username)
	return &key
}

func rawString(values map[string]json.RawMessage, key string) (string, bool) {
	raw, ok := values[key]
	if !ok || string(raw) == "null" {
		return "", false
	}
	var value string
	if json.Unmarshal(raw, &value) != nil {
		return "", false
	}
	return value, true
}

func rawBool(values map[string]json.RawMessage, key string) (bool, bool, error) {
	raw, ok := values[key]
	if !ok || string(raw) == "null" {
		return false, false, nil
	}
	var value bool
	if json.Unmarshal(raw, &value) != nil {
		return false, false, errors.New("invalid boolean")
	}
	return value, true, nil
}

func rawTime(values map[string]json.RawMessage, key string) (*time.Time, bool, error) {
	text, ok := rawString(values, key)
	if !ok {
		return nil, true, nil
	}
	parsed, err := time.Parse(time.RFC3339Nano, text)
	if err != nil {
		return nil, false, err
	}
	parsed = parsed.UTC()
	return &parsed, false, nil
}

func messageString(raw json.RawMessage) (string, bool) {
	if len(raw) == 0 || string(raw) == "null" {
		return "", false
	}
	var value string
	if json.Unmarshal(raw, &value) != nil {
		return "", false
	}
	return value, true
}

func rawInteger(values map[string]json.RawMessage, key string) (int64, bool, error) {
	raw, ok := values[key]
	if !ok || string(raw) == "null" {
		return 0, false, nil
	}
	return parseIntegerRaw(raw)
}

func parseIntegerRaw(raw json.RawMessage) (int64, bool, error) {
	var number json.Number
	if err := json.Unmarshal(raw, &number); err != nil {
		return 0, false, err
	}
	parsed, err := number.Int64()
	if err != nil || parsed < 0 || parsed > tokensMaxSafeInteger {
		return 0, false, errors.New("invalid integer")
	}
	return parsed, true, nil
}

func rawNumber(values map[string]json.RawMessage, key string) (float64, bool, error) {
	raw, ok := values[key]
	if !ok || string(raw) == "null" {
		return 0, false, nil
	}
	value, err := parseNumberRaw(raw)
	return value, err == nil, err
}

func parseNumberRaw(raw json.RawMessage) (float64, error) {
	var value float64
	if err := json.Unmarshal(raw, &value); err != nil || math.IsNaN(value) || math.IsInf(value, 0) || value < 0 || value > 1_000_000_000 {
		return 0, errors.New("invalid number")
	}
	return value, nil
}

func rawObject(values map[string]json.RawMessage, key string) (map[string]json.RawMessage, bool) {
	raw, ok := values[key]
	if !ok || string(raw) == "null" {
		return nil, false
	}
	object, ok := decodeRawObject(raw)
	return object, ok
}

func decodeRawObject(raw json.RawMessage) (map[string]json.RawMessage, bool) {
	var object map[string]json.RawMessage
	if json.Unmarshal(raw, &object) != nil || object == nil {
		return nil, false
	}
	return object, true
}

func appendMissing(current []string, path string) []string {
	for _, existing := range current {
		if existing == path {
			return current
		}
	}
	if len(current) >= tokensMaxMissingFields {
		return current
	}
	return append(current, path)
}

func appendMissingList(current []string, paths ...string) []string {
	for _, path := range paths {
		current = appendMissing(current, path)
	}
	return current
}

func intPointerIf(value int64, present bool) *int64 {
	if !present {
		return nil
	}
	return &value
}
func floatPointerIf(value float64, present bool) *float64 {
	if !present {
		return nil
	}
	return &value
}

func escapeTokensPointer(value string) string {
	return strings.ReplaceAll(strings.ReplaceAll(value, "~", "~0"), "/", "~1")
}

func validateTokensState(state *TokensStateDocument) error {
	if state == nil || state.SchemaVersion != tokensStateSchemaVersion {
		return errUnsupportedTokensSchema
	}
	switch state.Collector.Status {
	case "disabled", "initial", "available", "partial", "stale", "unavailable", "invalid_data":
	default:
		return errors.New("invalid tokens state")
	}
	if state.Collector.RetryStreak < 0 || state.Collector.RetryStreak > 32 ||
		state.Collector.RateLimitStreak < 0 || state.Collector.RateLimitStreak > 32 ||
		len(state.Collector.MissingFields) > tokensMaxMissingFields {
		return errors.New("invalid tokens state")
	}
	if state.AccountKey != nil && !tokensAccountKeyPattern.MatchString(*state.AccountKey) {
		return errors.New("invalid tokens state account binding")
	}
	switch state.Collector.Status {
	case "initial":
		if state.LastGoodSnapshot != nil || state.Collector.LastSuccessAt != nil || state.Collector.LastError != nil || len(state.Collector.MissingFields) != 0 {
			return errors.New("invalid initial tokens state")
		}
	case "available":
		if state.LastGoodSnapshot == nil || state.Collector.LastSuccessAt == nil || state.Collector.LastError != nil || len(state.Collector.MissingFields) != 0 {
			return errors.New("invalid available tokens state")
		}
	case "partial":
		if state.LastGoodSnapshot == nil || state.Collector.LastSuccessAt == nil || state.Collector.LastError == nil || state.Collector.LastError.Code != "partial_data" || len(state.Collector.MissingFields) == 0 {
			return errors.New("invalid partial tokens state")
		}
	case "stale":
		if state.LastGoodSnapshot == nil || state.Collector.LastSuccessAt == nil {
			return errors.New("invalid stale tokens state")
		}
	case "unavailable", "invalid_data":
		if state.Collector.LastAttemptAt == nil || state.Collector.LastError == nil {
			return errors.New("invalid failed tokens state")
		}
		if (state.LastGoodSnapshot == nil) != (state.Collector.LastSuccessAt == nil) {
			return errors.New("invalid failed tokens snapshot state")
		}
	}
	if state.Collector.LastError != nil && !validTokensErrorCode(state.Collector.LastError.Code) {
		return errors.New("invalid tokens state error")
	}
	if state.Collector.LastError != nil && state.Collector.LastError.OccurredAt.IsZero() {
		return errors.New("invalid tokens state error time")
	}
	for _, field := range state.Collector.MissingFields {
		if len(field) == 0 || len(field) > 128 || !tokensMissingFieldPattern.MatchString(field) {
			return errors.New("invalid tokens state missing field")
		}
	}
	if state.LastGoodSnapshot != nil {
		snapshot := state.LastGoodSnapshot
		if snapshot.Source != tokensSource || !tokensUsernamePattern.MatchString(snapshot.Account.Username) || snapshot.Account.Visibility != "public" ||
			(snapshot.HistoryWindowDays != 7 && snapshot.HistoryWindowDays != 30 && snapshot.HistoryWindowDays != 90) ||
			!validTokensDateRange(snapshot.UpstreamRanges.DateRange, true) ||
			!validTokensDateRange(snapshot.UpstreamRanges.ChartRange, false) || len(snapshot.DailyRecords) > tokensMaxDailyRecords ||
			state.AccountKey == nil || *state.AccountKey != tokensAccountKey(snapshot.Account.Username) || state.Collector.LastSuccessAt == nil {
			return errors.New("invalid tokens state")
		}
		if snapshot.CollectedAt.After(*state.Collector.LastSuccessAt) {
			return errors.New("invalid tokens state collection time")
		}
		previous := ""
		chartEnd, _ := time.Parse("2006-01-02", *snapshot.UpstreamRanges.ChartRange.End)
		windowStart := chartEnd.AddDate(0, 0, -(snapshot.HistoryWindowDays - 1)).Format("2006-01-02")
		for _, day := range snapshot.DailyRecords {
			if !validTokensDate(day.Date) || day.Date <= previous || len(day.Clients) > tokensMaxDailyClients ||
				day.Date < windowStart || day.Date > *snapshot.UpstreamRanges.ChartRange.End || !validTokensUsage(day.Usage) {
				return errors.New("invalid tokens state")
			}
			previous = day.Date
			for _, client := range day.Clients {
				if !validTokensLabel(client.Client) || len(client.Models) > tokensMaxModelsPerClient {
					return errors.New("invalid tokens state")
				}
				if client.Tokens != nil && *client.Tokens > tokensMaxSafeInteger || client.EstimatedCost != nil && (*client.EstimatedCost < 0 || *client.EstimatedCost > 1_000_000_000 || math.IsNaN(*client.EstimatedCost) || math.IsInf(*client.EstimatedCost, 0)) {
					return errors.New("invalid tokens state metric")
				}
				for _, model := range client.Models {
					if !validTokensLabel(model.Model) {
						return errors.New("invalid tokens state")
					}
					if model.Tokens != nil && *model.Tokens > tokensMaxSafeInteger || model.EstimatedCost != nil && (*model.EstimatedCost < 0 || *model.EstimatedCost > 1_000_000_000 || math.IsNaN(*model.EstimatedCost) || math.IsInf(*model.EstimatedCost, 0)) {
						return errors.New("invalid tokens state metric")
					}
				}
			}
		}
		if !validTokensUsage(snapshot.Totals) {
			return errors.New("invalid tokens state totals")
		}
	}
	return nil
}

func validTokensUsage(usage TokensUsage) bool {
	for _, value := range []*int64{usage.TotalTokens, usage.InputTokens, usage.OutputTokens, usage.CacheReadTokens, usage.CacheWriteTokens, usage.ReasoningTokens} {
		if value != nil && (*value < 0 || *value > tokensMaxSafeInteger) {
			return false
		}
	}
	return usage.EstimatedCost == nil || (*usage.EstimatedCost >= 0 && *usage.EstimatedCost <= 1_000_000_000 && !math.IsNaN(*usage.EstimatedCost) && !math.IsInf(*usage.EstimatedCost, 0))
}

func validTokensErrorCode(code string) bool {
	switch code {
	case "access_denied", "profile_not_public", "user_not_found", "rate_limited", "upstream_unavailable", "tls_failure", "invalid_response", "response_too_large", "partial_data", "configuration_invalid", "snapshot_corrupt", "unsupported_schema":
		return true
	default:
		return false
	}
}

func validTokensDateRange(value TokensDateRange, allowEmpty bool) bool {
	if value.Start == nil && value.End == nil {
		return allowEmpty
	}
	return value.Start != nil && value.End != nil && validTokensDate(*value.Start) && validTokensDate(*value.End) && *value.Start <= *value.End
}
