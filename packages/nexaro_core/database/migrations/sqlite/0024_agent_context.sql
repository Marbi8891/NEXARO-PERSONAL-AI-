-- Context Manager persistente de Agent Runtime (ADR-0045).
CREATE TABLE agent_context_items (
    id TEXT PRIMARY KEY,
    owner_user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN (
        'objective','specification','requirement','architecture_decision',
        'execution_state','pending_task','previous_result'
    )),
    context_key TEXT NOT NULL,
    content TEXT NOT NULL,
    source TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(owner_user_id, project_id, kind, context_key)
);
CREATE INDEX idx_agent_context_project
    ON agent_context_items(owner_user_id, project_id, kind, updated_at DESC);
