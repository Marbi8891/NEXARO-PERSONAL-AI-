-- NEXARO Learning Engine 1.0. Metadata only; no prompts or generated content.
CREATE TABLE IF NOT EXISTS learning_decisions (
    decision_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    task TEXT NOT NULL CHECK (task IN ('cybersecurity','coding','data','science','research','writing','reasoning','general')),
    features_json TEXT NOT NULL,
    candidates_json TEXT NOT NULL,
    baseline_model TEXT NOT NULL,
    selected_model TEXT NOT NULL,
    feedback_rating INTEGER CHECK (feedback_rating BETWEEN 1 AND 5),
    reward REAL CHECK (reward BETWEEN 0.0 AND 1.0),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    feedback_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_learning_decisions_user ON learning_decisions(user_id, created_at);
CREATE TABLE IF NOT EXISTS learning_policy (
    id INTEGER PRIMARY KEY CHECK (id=1),
    version INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL CHECK (status IN ('collecting','candidate','active','disabled')),
    alpha REAL NOT NULL DEFAULT 0.25,
    observations INTEGER NOT NULL DEFAULT 0,
    policy_json TEXT NOT NULL DEFAULT '{}',
    trained_at TEXT,
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
INSERT OR IGNORE INTO learning_policy(id,status,policy_json) VALUES (1,'collecting','{}');
