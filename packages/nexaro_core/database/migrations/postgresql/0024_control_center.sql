-- NEXARO Control Center (ADR-0052). Paridad con sqlite/0024_control_center.sql.
CREATE TABLE metric_samples (
    ts bigint PRIMARY KEY,
    cpu_percent double precision,
    load_1m double precision,
    memory_percent double precision,
    memory_bytes bigint,
    disk_percent double precision,
    requests_total bigint NOT NULL,
    errors_5xx bigint NOT NULL,
    latency_p95_ms double precision,
    generations_active integer NOT NULL
);

CREATE TABLE alerts (
    id text PRIMARY KEY,
    rule text NOT NULL,
    target text NOT NULL DEFAULT '',
    severity text NOT NULL CHECK (severity IN ('info', 'warning', 'critical')),
    status text NOT NULL CHECK (status IN ('open', 'acknowledged', 'resolved')),
    message text NOT NULL,
    value double precision,
    first_seen bigint NOT NULL,
    last_seen bigint NOT NULL,
    occurrences integer NOT NULL DEFAULT 1 CHECK (occurrences >= 1),
    acknowledged_by uuid REFERENCES users(id) ON DELETE SET NULL,
    acknowledged_at bigint,
    resolved_at bigint,
    CHECK ((status = 'resolved') = (resolved_at IS NOT NULL)),
    CHECK (status <> 'acknowledged' OR acknowledged_at IS NOT NULL)
);
CREATE UNIQUE INDEX alerts_one_active ON alerts (rule, target) WHERE status <> 'resolved';
CREATE INDEX alerts_by_time ON alerts (last_seen DESC);

CREATE TABLE control_thresholds (
    key text PRIMARY KEY,
    warning double precision NOT NULL,
    critical double precision NOT NULL,
    updated_at bigint NOT NULL,
    updated_by uuid REFERENCES users(id) ON DELETE SET NULL,
    CHECK (warning <= critical)
);

CREATE TABLE service_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    service text NOT NULL,
    status text NOT NULL,
    previous text,
    detail text,
    ts bigint NOT NULL
);
CREATE INDEX service_events_by_service ON service_events (service, ts DESC);
