-- Reservas transaccionales del presupuesto cloud mensual (issue #14).
-- La aplicación actual ejecuta SQLite; se mantiene el DDL PostgreSQL equivalente para paridad.
CREATE TABLE IF NOT EXISTS model_usage_budget_reservations (
    id text PRIMARY KEY,
    month_key text NOT NULL CHECK (length(month_key) = 7),
    reserved_usd double precision NOT NULL CHECK (reserved_usd > 0),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_model_usage_budget_month
    ON model_usage_budget_reservations (month_key);
