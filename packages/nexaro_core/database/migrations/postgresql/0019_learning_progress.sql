-- Learning Hub (ADR-0032). Mismas columnas y reglas que sqlite/0019_learning_progress.sql.
CREATE TABLE learning_progress (
    user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    course_id text NOT NULL CHECK (length(course_id) BETWEEN 1 AND 64),
    lesson_id text NOT NULL CHECK (length(lesson_id) BETWEEN 1 AND 64),
    status text NOT NULL CHECK (status IN ('not_started', 'in_progress', 'completed')),
    notes text NOT NULL DEFAULT '' CHECK (length(notes) <= 3000),
    completed_at timestamptz,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, course_id, lesson_id)
);
CREATE INDEX idx_learning_progress_recent ON learning_progress(user_id, status, updated_at);
