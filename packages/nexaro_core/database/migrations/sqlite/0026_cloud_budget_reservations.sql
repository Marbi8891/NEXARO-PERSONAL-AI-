-- Reservas transaccionales del presupuesto cloud mensual (issue #14).
-- Las reservas activas no caducan automáticamente: una caída después de invocar el proveedor
-- puede haber generado coste. La reconciliación de reservas antiguas es una operación manual.
CREATE TABLE IF NOT EXISTS model_usage_budget_reservations (
    id TEXT PRIMARY KEY,
    month_key TEXT NOT NULL CHECK (length(month_key) = 7),
    reserved_usd REAL NOT NULL CHECK (reserved_usd > 0),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
CREATE INDEX IF NOT EXISTS idx_model_usage_budget_month
    ON model_usage_budget_reservations (month_key);
