-- NEXARO Control Center (ADR-0052): histórico de métricas, alertas deduplicadas, umbrales
-- editables y cambios de estado de servicios. Ver postgresql/0024_control_center.sql.
-- Solo métricas agregadas: ni rutas, ni IPs, ni contenido.
CREATE TABLE metric_samples (
    ts INTEGER PRIMARY KEY,                -- epoch en segundos
    cpu_percent REAL,                      -- uso de CPU del contenedor (cgroup), 0-100 por CPU asignada
    load_1m REAL,
    memory_percent REAL,
    memory_bytes INTEGER,
    disk_percent REAL,
    requests_total INTEGER NOT NULL,       -- contador acumulado desde el arranque del proceso
    errors_5xx INTEGER NOT NULL,           -- idem
    latency_p95_ms REAL,
    generations_active INTEGER NOT NULL
);

CREATE TABLE alerts (
    id TEXT PRIMARY KEY,
    rule TEXT NOT NULL,
    target TEXT NOT NULL DEFAULT '',
    severity TEXT NOT NULL CHECK (severity IN ('info', 'warning', 'critical')),
    status TEXT NOT NULL CHECK (status IN ('open', 'acknowledged', 'resolved')),
    message TEXT NOT NULL,
    value REAL,
    first_seen INTEGER NOT NULL,
    last_seen INTEGER NOT NULL,
    occurrences INTEGER NOT NULL DEFAULT 1 CHECK (occurrences >= 1),
    acknowledged_by TEXT REFERENCES users(id) ON DELETE SET NULL,
    acknowledged_at INTEGER,
    resolved_at INTEGER,
    CHECK ((status = 'resolved') = (resolved_at IS NOT NULL)),
    CHECK (status <> 'acknowledged' OR acknowledged_at IS NOT NULL)
);
-- Deduplicación: como mucho una alerta viva por regla y objetivo.
CREATE UNIQUE INDEX alerts_one_active ON alerts (rule, target) WHERE status <> 'resolved';
CREATE INDEX alerts_by_time ON alerts (last_seen DESC);

CREATE TABLE control_thresholds (
    key TEXT PRIMARY KEY,
    warning REAL NOT NULL,
    critical REAL NOT NULL,
    updated_at INTEGER NOT NULL,
    updated_by TEXT REFERENCES users(id) ON DELETE SET NULL,
    CHECK (warning <= critical)
);

CREATE TABLE service_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    service TEXT NOT NULL,
    status TEXT NOT NULL,
    previous TEXT,
    detail TEXT,
    ts INTEGER NOT NULL
);
CREATE INDEX service_events_by_service ON service_events (service, ts DESC);
