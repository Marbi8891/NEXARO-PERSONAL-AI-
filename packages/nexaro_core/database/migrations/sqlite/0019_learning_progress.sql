-- Learning Hub (ADR-0032). Ver postgresql/0019_learning_progress.sql.
-- El currículo vive en el código (products/learning/content.py, versionado con la aplicación);
-- aquí solo el progreso y las notas de cada usuario, que nadie más ve. Una lección retirada del
-- currículo deja su fila sin efecto: la API solo devuelve progreso de lecciones existentes.
CREATE TABLE learning_progress (
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    course_id TEXT NOT NULL CHECK (length(course_id) BETWEEN 1 AND 64),
    lesson_id TEXT NOT NULL CHECK (length(lesson_id) BETWEEN 1 AND 64),
    status TEXT NOT NULL CHECK (status IN ('not_started', 'in_progress', 'completed')),
    notes TEXT NOT NULL DEFAULT '' CHECK (length(notes) <= 3000),
    completed_at TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, course_id, lesson_id)
);
CREATE INDEX idx_learning_progress_recent ON learning_progress(user_id, status, updated_at);
