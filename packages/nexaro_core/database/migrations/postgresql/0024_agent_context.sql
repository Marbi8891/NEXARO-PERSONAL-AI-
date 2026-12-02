-- Context Manager persistente de Agent Runtime (ADR-0045).
CREATE TABLE agent_context_items (
    id uuid PRIMARY KEY,
    owner_user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id text NOT NULL,
    kind text NOT NULL CHECK(kind IN (
        'objective','specification','requirement','architecture_decision',
        'execution_state','pending_task','previous_result'
    )),
    context_key text NOT NULL,
    content text NOT NULL,
    source text NOT NULL,
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL,
    UNIQUE(owner_user_id, project_id, kind, context_key)
);
CREATE INDEX idx_agent_context_project
    ON agent_context_items(owner_user_id, project_id, kind, updated_at DESC);
