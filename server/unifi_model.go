package main

// UniFi telemetry is an optional generic remote observation domain with
// capabilities projected only from verified runtime Catalog identity.
// It never participates in Device v2 identity or device online/offline status.
type UniFiTransportStatus string

const (
	UniFiTransportDisabled     UniFiTransportStatus = "disabled"
	UniFiTransportNotCollected UniFiTransportStatus = "not_collected"
	UniFiTransportAvailable    UniFiTransportStatus = "available"
	UniFiTransportUnavailable  UniFiTransportStatus = "unavailable"
)

type UniFiCapabilityState string

const (
	UniFiCapabilitySupported   UniFiCapabilityState = "supported"
	UniFiCapabilityUnknown     UniFiCapabilityState = "unknown"
	UniFiCapabilityUnsupported UniFiCapabilityState = "unsupported"
)

type UniFiPresenceState string

const (
	UniFiPresencePresent      UniFiPresenceState = "present"
	UniFiPresenceNotPresent   UniFiPresenceState = "not_present"
	UniFiPresenceNotPopulated UniFiPresenceState = "not_populated"
	UniFiPresenceUnknown      UniFiPresenceState = "unknown"
)

type UniFiObservationState string

const (
	UniFiObservationNotObserved     UniFiObservationState = "not_observed"
	UniFiObservationObserved        UniFiObservationState = "observed"
	UniFiObservationObservedZeroRPM UniFiObservationState = "observed_zero_rpm"
	UniFiObservationUnknown         UniFiObservationState = "unknown"
)

type UniFiStats struct {
	Configured    bool                `json:"configured"`
	Profile       *string             `json:"profile"`
	Transport     UniFiTransportStats `json:"transport"`
	API           *UniFiAPIStats      `json:"api,omitempty"`
	RPS           *UniFiRPSStats      `json:"rps,omitempty"`
	System        *UniFiSystemStats   `json:"system"`
	Fans          []UniFiFanStats     `json:"fans"`
	Power         *UniFiPowerProfile  `json:"power,omitempty"`
	PoE           *UniFiPoEProfile    `json:"poe,omitempty"`
	PowerSupplies []UniFiPowerStats   `json:"power_supplies"`
	Storage       UniFiStorageStats   `json:"storage"`
	Diagnostics   UniFiDiagnostics    `json:"diagnostics"`
	UpdatedAt     *string             `json:"updated_at"`
	Stale         bool                `json:"stale"`
	Error         *ExtensionError     `json:"error"`
}

type UniFiTransportStats struct {
	Status      UniFiTransportStatus `json:"status"`
	LastAttempt *string              `json:"last_attempt"`
	LastSuccess *string              `json:"last_success"`
}

type UniFiAPIStats struct {
	Enabled     bool               `json:"enabled"`
	Status      string             `json:"status"`
	LastAttempt *string            `json:"last_attempt"`
	LastSuccess *string            `json:"last_success"`
	Endpoints   []UniFiAPIEndpoint `json:"endpoints"`
	Summary     *UniFiAPISummary   `json:"summary"`
	Telemetry   *UniFiAPITelemetry `json:"telemetry"`
	Error       *ExtensionError    `json:"error"`
}

type UniFiAPIEndpoint struct {
	Name       string          `json:"name"`
	Required   bool            `json:"required"`
	Status     string          `json:"status"`
	HTTPStatus *int            `json:"http_status"`
	Error      *ExtensionError `json:"error"`
}

type UniFiAPISummary struct {
	Model              *string `json:"model,omitempty"`
	Firmware           *string `json:"firmware,omitempty"`
	ApplicationVersion *string `json:"application_version,omitempty"`
}

type UniFiAPITelemetry struct {
	Site         *UniFiAPISite           `json:"site,omitempty"`
	Identity     *UniFiAPIIdentity       `json:"identity"`
	Controller   *UniFiAPIController     `json:"controller"`
	WANs         []UniFiAPIWAN           `json:"wans"`
	Uplinks      []UniFiAPIUplink        `json:"uplinks"`
	Temperatures []UniFiAPITemperature   `json:"temperatures"`
	Clients      *UniFiAPIClientSummary  `json:"clients"`
	Devices      *UniFiAPIDeviceSummary  `json:"devices"`
	Networks     *UniFiAPINetworkSummary `json:"networks"`
	Ports        []UniFiAPIPort          `json:"ports"`
	PortSummary  *UniFiAPIPortSummary    `json:"port_summary"`
	LAGs         []UniFiAPILAG           `json:"lags"`
	Topology     *UniFiAPITopology       `json:"topology"`
	Anomalies    *UniFiAPIAnomalies      `json:"anomalies"`
}

// UniFiRPSStats is an independent optional component. Static RPS capabilities
// are Catalog metadata; runtime telemetry is kept on individual DC outputs.
type UniFiRPSStats struct {
	SchemaVersion    int              `json:"schema_version"`
	Source           string           `json:"source"`
	Supported        bool             `json:"supported"`
	CollectionStatus string           `json:"collection_status"`
	Observed         bool             `json:"observed"`
	CollectedAt      *string          `json:"collected_at"`
	Stale            bool             `json:"stale"`
	Error            *ExtensionError  `json:"error"`
	Devices          []UniFiRPSDevice `json:"devices"`
}

type UniFiRPSDevice struct {
	DeviceID                *string               `json:"device_id"`
	Model                   *string               `json:"model"`
	LegacyModel             *string               `json:"legacy_model"`
	ModelID                 *string               `json:"model_id"`
	ModelProfileStatus      string                `json:"model_profile_status"`
	Capabilities            *UniFiRPSCapabilities `json:"capabilities"`
	Status                  string                `json:"status"`
	Firmware                *string               `json:"firmware"`
	IdentityStatus          string                `json:"identity_status"`
	TelemetryObserved       bool                  `json:"telemetry_observed"`
	ObservedAt              *string               `json:"observed_at"`
	Stale                   bool                  `json:"stale"`
	Ports                   []UniFiRPSPort        `json:"ports"`
	TotalOutputPowerW       *float64              `json:"total_output_power_w"`
	TotalOutputPowerQuality string                `json:"total_output_power_quality"`
}

type UniFiRPSCapabilities struct {
	SchemaVersion       int                         `json:"schema_version"`
	CanonicalSKU        string                      `json:"canonical_sku"`
	DisplayName         string                      `json:"display_name"`
	DeviceType          string                      `json:"device_type"`
	ManagementInterface UniFiRPSManagementInterface `json:"management_interface"`
	DCOutputs           UniFiRPSDCOutputs           `json:"dc_outputs"`
	DCPowerRails        []UniFiRPSStaticRail        `json:"dc_power_rails"`
}

type UniFiRPSManagementInterface struct {
	Type       string `json:"type"`
	Count      int    `json:"count"`
	Connector  string `json:"connector"`
	SpeedMbps  int    `json:"speed_mbps"`
	EvidenceID string `json:"evidence_id"`
}

type UniFiRPSDCOutputs struct {
	Complete bool               `json:"complete"`
	Items    []UniFiRPSDCOutput `json:"items"`
}

type UniFiRPSDCOutput struct {
	Index int    `json:"index"`
	Kind  string `json:"kind"`
	Label string `json:"label"`
}

type UniFiRPSStaticRail struct {
	ID              string  `json:"id"`
	NominalVoltageV float64 `json:"nominal_voltage_v"`
	MaxCapacityW    float64 `json:"max_capacity_w"`
	EvidenceID      string  `json:"evidence_id"`
}

type UniFiRPSPort struct {
	Index                int               `json:"index"`
	ConnectionState      string            `json:"connection_state"`
	PowerActive          *bool             `json:"power_active"`
	PowerDelivering      *bool             `json:"power_delivering"`
	ProtectedDeviceID    *string           `json:"protected_device_id"`
	ProtectedDeviceModel *string           `json:"protected_device_model"`
	RelationshipStatus   string            `json:"relationship_status"`
	ObservedAt           *string           `json:"observed_at"`
	Output12V            UniFiRPSBusOutput `json:"output_12v"`
	Output54V            UniFiRPSBusOutput `json:"output_54v"`
	MeasuredPowerW       *float64          `json:"measured_power_w"`
	PowerQuality         string            `json:"power_quality"`
}

type UniFiRPSBusOutput struct {
	VoltageV *float64 `json:"voltage_v"`
	CurrentA *float64 `json:"current_a"`
	PowerW   *float64 `json:"power_w"`
}

type UniFiAPISite struct {
	IntegrationID     *string `json:"integration_id,omitempty"`
	InternalReference *string `json:"internal_reference,omitempty"`
	Name              *string `json:"name,omitempty"`
}

type UniFiAPIIdentity struct {
	Model         *string  `json:"model,omitempty"`
	DisplayName   *string  `json:"display_name,omitempty"`
	Firmware      *string  `json:"firmware,omitempty"`
	Status        *string  `json:"status,omitempty"`
	UptimeSeconds *float64 `json:"uptime_seconds,omitempty"`
}

type UniFiAPIController struct {
	ApplicationVersion *string `json:"application_version,omitempty"`
	Build              *string `json:"build,omitempty"`
	UpdateAvailable    *bool   `json:"update_available,omitempty"`
	State              *string `json:"state,omitempty"`
}

type UniFiAPIWAN struct {
	ID                      *string            `json:"id,omitempty"`
	NetworkGroup            *string            `json:"network_group,omitempty"`
	Role                    *string            `json:"role,omitempty"`
	ASN                     *string            `json:"asn,omitempty"`
	Name                    *string            `json:"name,omitempty"`
	Interface               *string            `json:"interface,omitempty"`
	ISP                     *string            `json:"isp,omitempty"`
	LinkState               *string            `json:"link_state,omitempty"`
	Gateway                 *string            `json:"gateway,omitempty"`
	SLAStatus               *string            `json:"sla_status,omitempty"`
	Online                  *bool              `json:"online,omitempty"`
	Active                  *bool              `json:"active,omitempty"`
	Standby                 *bool              `json:"standby,omitempty"`
	UptimeSeconds           *float64           `json:"uptime_seconds,omitempty"`
	DowntimeSeconds         *float64           `json:"downtime_seconds,omitempty"`
	LatencyMs               *float64           `json:"latency_ms,omitempty"`
	PacketLossPercent       *float64           `json:"packet_loss_percent,omitempty"`
	JitterMs                *float64           `json:"jitter_ms,omitempty"`
	LinkSpeedMbps           *float64           `json:"link_speed_mbps,omitempty"`
	RxBPS                   *int64             `json:"rx_bps,omitempty"`
	TxBPS                   *int64             `json:"tx_bps,omitempty"`
	RxBytes                 *int64             `json:"rx_bytes,omitempty"`
	TxBytes                 *int64             `json:"tx_bytes,omitempty"`
	ConfiguredUpstreamBPS   *int64             `json:"configured_upstream_bps,omitempty"`
	ConfiguredDownstreamBPS *int64             `json:"configured_downstream_bps,omitempty"`
	FailoverState           *string            `json:"failover_state,omitempty"`
	LoadBalancingState      *string            `json:"load_balancing_state,omitempty"`
	Speedtest               *UniFiAPISpeedtest `json:"speedtest,omitempty"`
}

type UniFiAPISpeedtest struct {
	Observed     bool     `json:"observed"`
	Timestamp    *string  `json:"timestamp,omitempty"`
	LatencyMs    *float64 `json:"latency_ms,omitempty"`
	DownloadMbps *float64 `json:"download_mbps,omitempty"`
	UploadMbps   *float64 `json:"upload_mbps,omitempty"`
}

type UniFiAPIUplink struct {
	Name               *string  `json:"name,omitempty"`
	LinkState          *string  `json:"link_state,omitempty"`
	SpeedMbps          *float64 `json:"speed_mbps,omitempty"`
	Duplex             *string  `json:"duplex,omitempty"`
	WANID              *string  `json:"wan_id,omitempty"`
	DeviceID           *string  `json:"device_id,omitempty"`
	ManagementIP       *string  `json:"management_ip,omitempty"`
	Model              *string  `json:"model,omitempty"`
	ModelID            *string  `json:"model_id,omitempty"`
	ModelProfileStatus *string  `json:"model_profile_status,omitempty"`
	DeviceType         *string  `json:"device_type,omitempty"`
	Online             *bool    `json:"online,omitempty"`
}

type UniFiAPITemperature struct {
	ID      string  `json:"id"`
	Label   string  `json:"label"`
	Celsius float64 `json:"celsius"`
	Source  string  `json:"source"`
}

type UniFiAPIPort struct {
	DeviceID              string       `json:"device_id"`
	PortIndex             int          `json:"port_idx"`
	Name                  *string      `json:"name,omitempty"`
	Media                 *string      `json:"media,omitempty"`
	Connector             *string      `json:"connector,omitempty"`
	Roles                 []string     `json:"roles,omitempty"`
	PoEIn                 *bool        `json:"poe_in,omitempty"`
	PoEOut                *bool        `json:"poe_out,omitempty"`
	PoEStandard           *string      `json:"poe_standard,omitempty"`
	ModelID               *string      `json:"model_id,omitempty"`
	ModelProfileStatus    *string      `json:"model_profile_status,omitempty"`
	Enabled               *bool        `json:"enabled,omitempty"`
	Up                    *bool        `json:"up,omitempty"`
	SpeedMbps             *float64     `json:"speed_mbps,omitempty"`
	MaxSpeedMbps          *float64     `json:"max_speed_mbps,omitempty"`
	Duplex                *bool        `json:"duplex,omitempty"`
	Autoneg               *bool        `json:"autoneg,omitempty"`
	Uplink                *bool        `json:"uplink,omitempty"`
	RxBytes               *int64       `json:"rx_bytes,omitempty"`
	TxBytes               *int64       `json:"tx_bytes,omitempty"`
	RxPackets             *int64       `json:"rx_packets,omitempty"`
	TxPackets             *int64       `json:"tx_packets,omitempty"`
	RxErrors              *int64       `json:"rx_errors,omitempty"`
	TxErrors              *int64       `json:"tx_errors,omitempty"`
	RxDropped             *int64       `json:"rx_dropped,omitempty"`
	TxDropped             *int64       `json:"tx_dropped,omitempty"`
	RxMulticast           *int64       `json:"rx_multicast,omitempty"`
	TxMulticast           *int64       `json:"tx_multicast,omitempty"`
	RxBroadcast           *int64       `json:"rx_broadcast,omitempty"`
	TxBroadcast           *int64       `json:"tx_broadcast,omitempty"`
	RxBPS                 *int64       `json:"rx_bps,omitempty"`
	TxBPS                 *int64       `json:"tx_bps,omitempty"`
	RxUtilizationPct      *float64     `json:"rx_utilization_pct,omitempty"`
	TxUtilizationPct      *float64     `json:"tx_utilization_pct,omitempty"`
	PoE                   *UniFiAPIPoE `json:"poe,omitempty"`
	PoEPassthroughEnabled *bool        `json:"poe_passthrough_enabled,omitempty"`
	PeerCount             *int         `json:"peer_count,omitempty"`
}

type UniFiAPIPoE struct {
	Supported *bool    `json:"supported,omitempty"`
	Enabled   *bool    `json:"enabled,omitempty"`
	Active    *bool    `json:"active,omitempty"`
	State     *string  `json:"state,omitempty"`
	Mode      *string  `json:"mode,omitempty"`
	Class     *string  `json:"class,omitempty"`
	PowerW    *float64 `json:"power_w,omitempty"`
	MaxPowerW *float64 `json:"max_power_w,omitempty"`
	VoltageV  *float64 `json:"voltage_v,omitempty"`
	CurrentMA *float64 `json:"current_ma,omitempty"`
	Good      *bool    `json:"good,omitempty"`
}

type UniFiAPIPortSummary struct {
	Total          int      `json:"total"`
	Up             int      `json:"up"`
	Down           int      `json:"down"`
	PoEActive      int      `json:"poe_active"`
	PoETotalPowerW *float64 `json:"poe_total_power_w,omitempty"`
	PoETotalSource string   `json:"poe_total_source,omitempty"`
	PoEMaxPowerW   *float64 `json:"poe_max_power_w,omitempty"`
}

type UniFiAPILAG struct {
	LAGID  string `json:"lag_id"`
	Member string `json:"lag_member"`
}

type UniFiAPITopologyLink struct {
	SourceDeviceID *string `json:"source_device_id,omitempty"`
	TargetDeviceID *string `json:"target_device_id,omitempty"`
	State          *string `json:"state,omitempty"`
}

type UniFiAPITopology struct {
	LinkCount int                    `json:"link_count"`
	Links     []UniFiAPITopologyLink `json:"links"`
}

type UniFiAPIAnomalies struct {
	AnomalyCount      int      `json:"anomaly_count"`
	AffectedPortCount int      `json:"affected_port_count"`
	RecentTypes       []string `json:"recent_types"`
}

type UniFiAPIClientSummary struct {
	Total    int  `json:"total"`
	Wired    *int `json:"wired"`
	Wireless *int `json:"wireless"`
	Observed bool `json:"observed"`
}

type UniFiAPIDeviceSummary struct {
	Total   int              `json:"total"`
	Online  int              `json:"online"`
	Offline int              `json:"offline"`
	ByType  map[string]int   `json:"by_type"`
	Items   []UniFiAPIDevice `json:"items,omitempty"`
}

type UniFiAPIDevice struct {
	DeviceID           string                      `json:"device_id"`
	Name               *string                     `json:"name,omitempty"`
	Model              *string                     `json:"model,omitempty"`
	ModelID            *string                     `json:"model_id,omitempty"`
	ModelProfileStatus *string                     `json:"model_profile_status,omitempty"`
	DeviceType         *string                     `json:"device_type,omitempty"`
	ManagementIP       *string                     `json:"management_ip,omitempty"`
	Online             *bool                       `json:"online,omitempty"`
	Capabilities       *UniFiAPIDeviceCapabilities `json:"capabilities,omitempty"`
	PoE                *UniFiAPIDevicePoERuntime   `json:"poe,omitempty"`
}

type UniFiAPIDeviceCapabilities struct {
	PoE *UniFiAPIDevicePoECapability `json:"poe,omitempty"`
}

type UniFiAPIDevicePoECapability struct {
	AbsoluteMaxPoEBudgetW *float64 `json:"absolute_max_poe_budget_w"`
}

type UniFiAPIDevicePoERuntime struct {
	CurrentPowerW *float64 `json:"current_power_w,omitempty"`
	CurrentSource string   `json:"current_source,omitempty"`
}

type UniFiAPINetworkSummary struct {
	Total int `json:"total"`
	VLAN  int `json:"vlan"`
}

type UniFiSystemStats struct {
	CPUModel        *string           `json:"cpu_model"`
	CPUUsagePercent *float64          `json:"cpu_usage_percent"`
	CPUUsageReason  *string           `json:"cpu_usage_reason"`
	CPUTemperatureC *float64          `json:"cpu_temperature_c"`
	Memory          *UniFiMemoryStats `json:"memory"`
	UptimeSeconds   *float64          `json:"uptime_seconds"`
	LoadAverage     *UniFiLoadAverage `json:"load_average"`
}

type UniFiMemoryStats struct {
	TotalBytes      *int64   `json:"total_bytes"`
	AvailableBytes  *int64   `json:"available_bytes"`
	FreeBytes       *int64   `json:"free_bytes"`
	BuffersBytes    *int64   `json:"buffers_bytes"`
	CachedBytes     *int64   `json:"cached_bytes"`
	SwapTotalBytes  *int64   `json:"swap_total_bytes"`
	SwapFreeBytes   *int64   `json:"swap_free_bytes"`
	UsedBytes       *int64   `json:"used_bytes"`
	UsedPercent     *float64 `json:"used_percent"`
	AvailableSource string   `json:"available_source"`
}

type UniFiLoadAverage struct {
	OneMinute      *float64 `json:"one_minute"`
	FiveMinutes    *float64 `json:"five_minutes"`
	FifteenMinutes *float64 `json:"fifteen_minutes"`
}

type UniFiFanStats struct {
	ID        string                `json:"id"`
	Supported UniFiCapabilityState  `json:"supported"`
	Present   UniFiPresenceState    `json:"present"`
	Observed  bool                  `json:"observed"`
	RPM       *int                  `json:"rpm"`
	State     UniFiObservationState `json:"state"`
	Error     *ExtensionError       `json:"error"`
}

type UniFiPowerStats struct {
	ID           string                `json:"id"`
	Supported    UniFiCapabilityState  `json:"supported"`
	Present      UniFiPresenceState    `json:"present"`
	Observed     bool                  `json:"observed"`
	State        UniFiObservationState `json:"state"`
	PowerW       *float64              `json:"power_w,omitempty"`
	FanRPM       *int                  `json:"fan_rpm,omitempty"`
	TemperatureC *float64              `json:"temperature_c,omitempty"`
	Error        *ExtensionError       `json:"error"`
}

type UniFiPowerProfile struct {
	Supported                    bool                      `json:"supported"`
	PSUSlots                     int                       `json:"psu_slots"`
	PSUUnitCapacityW             *float64                  `json:"psu_unit_capacity_w"`
	ControllerReferenceCapacityW *float64                  `json:"controller_reference_capacity_w"`
	MaxDeviceConsumptionW        *float64                  `json:"max_device_consumption_w"`
	AbsoluteMaxPoEBudgetW        *float64                  `json:"absolute_max_poe_budget_w"`
	PowerProfiles                []UniFiPowerSourceProfile `json:"power_profiles"`
}

type UniFiPowerFieldEvidence struct {
	Status      string   `json:"status"`
	EvidenceIDs []string `json:"evidence_ids"`
	SourceNote  *string  `json:"source_note,omitempty"`
}

type UniFiPowerSourceProfile struct {
	ID             string                             `json:"id"`
	Status         string                             `json:"status"`
	SelectionMode  string                             `json:"selection_mode"`
	InputMethod    string                             `json:"input_method"`
	InputPoEClass  *string                            `json:"input_poe_class"`
	InputCapacityW *float64                           `json:"input_capacity_w"`
	PoEBudgetW     *float64                           `json:"poe_budget_w"`
	FieldEvidence  map[string]UniFiPowerFieldEvidence `json:"field_evidence"`
}

type UniFiPoEProfile struct {
	Supported             bool               `json:"supported"`
	AbsoluteMaxPoEBudgetW *float64           `json:"absolute_max_poe_budget_w"`
	TotalMaxPowerW        *float64           `json:"total_max_power_w,omitempty"`
	PortMaxPowerW         map[string]float64 `json:"port_max_power_w"`
}

type UniFiStorageStats struct {
	EMMC *UniFiStorageCapability `json:"emmc,omitempty"`
	SSD  *UniFiStorageCapability `json:"ssd,omitempty"`
	HDD  *UniFiStorageCapability `json:"hdd,omitempty"`
	NVMe UniFiStorageCapability  `json:"nvme"`
	SATA *UniFiStorageCapability `json:"sata_ssd,omitempty"`
	TF   *UniFiStorageCapability `json:"tf,omitempty"`
}

type UniFiStorageCapability struct {
	Supported            UniFiCapabilityState `json:"supported"`
	Present              UniFiPresenceState   `json:"present"`
	Observed             bool                 `json:"observed"`
	CapacityBytes        *int64               `json:"capacity_bytes,omitempty"`
	FilesystemTotalBytes *int64               `json:"filesystem_total_bytes,omitempty"`
	UsedBytes            *int64               `json:"used_bytes,omitempty"`
	AvailableBytes       *int64               `json:"available_bytes,omitempty"`
	UsagePercent         *float64             `json:"usage_percent,omitempty"`
}

type UniFiDiagnostics struct {
	CollectionStatus    string                    `json:"collection_status"`
	HardwareCacheStatus string                    `json:"hardware_cache_status,omitempty"`
	Ignored             []UniFiIgnoredObservation `json:"ignored_observations"`
}

type UniFiIgnoredObservation struct {
	ID     string `json:"id"`
	Reason string `json:"reason"`
}

func NewNotReportedUniFiStats() UniFiStats {
	return UniFiStats{
		Configured:    false,
		Transport:     UniFiTransportStats{Status: UniFiTransportDisabled},
		Fans:          make([]UniFiFanStats, 0),
		PowerSupplies: make([]UniFiPowerStats, 0),
		Storage: UniFiStorageStats{NVMe: UniFiStorageCapability{
			Supported: UniFiCapabilityUnknown,
			Present:   UniFiPresenceUnknown,
			Observed:  false,
		}},
		Diagnostics: UniFiDiagnostics{CollectionStatus: "not_collected", Ignored: make([]UniFiIgnoredObservation, 0)},
	}
}

func newDegradedUniFiStats(code string) *UniFiStats {
	stats := NewNotReportedUniFiStats()
	profile := "unknown"
	stats.Configured = true
	stats.Profile = &profile
	stats.Transport.Status = UniFiTransportUnavailable
	stats.Stale = true
	stats.Error = newPipelineError("unifi", code)
	return &stats
}
