PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS schema_migrations (
    version TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    display_name TEXT NOT NULL,
    profile_kind TEXT NOT NULL DEFAULT 'local',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS sources (
    source_id INTEGER PRIMARY KEY,
    source_code TEXT NOT NULL UNIQUE,
    source_title TEXT NOT NULL,
    source_type TEXT NOT NULL,
    source_note TEXT
);

CREATE TABLE IF NOT EXISTS classification_axes (
    axis_id INTEGER PRIMARY KEY,
    axis_code TEXT NOT NULL UNIQUE,
    axis_name TEXT NOT NULL,
    description TEXT
);

CREATE TABLE IF NOT EXISTS classification_terms (
    term_id INTEGER PRIMARY KEY,
    axis_id INTEGER NOT NULL REFERENCES classification_axes(axis_id) ON DELETE CASCADE,
    parent_term_id INTEGER REFERENCES classification_terms(term_id) ON DELETE SET NULL,
    term_code TEXT NOT NULL,
    term_name TEXT NOT NULL,
    description TEXT,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    UNIQUE (axis_id, term_code)
);

CREATE TABLE IF NOT EXISTS questions (
    question_id INTEGER PRIMARY KEY,
    question_uid TEXT NOT NULL UNIQUE,
    topic TEXT NOT NULL,
    subtopic TEXT,
    microtopic TEXT,
    system_area TEXT,
    difficulty TEXT,
    question_type TEXT,
    stem TEXT NOT NULL,
    explanation TEXT,
    teaching_point TEXT,
    relevance_score REAL,
    source_batch TEXT,
    source_rotation_id TEXT,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('draft', 'active', 'retired', 'needs_review')),
    dataset_scope TEXT NOT NULL DEFAULT 'private'
        CHECK (dataset_scope IN ('private', 'demo', 'public')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS question_classifications (
    question_classification_id INTEGER PRIMARY KEY,
    question_id INTEGER NOT NULL REFERENCES questions(question_id) ON DELETE CASCADE,
    term_id INTEGER NOT NULL REFERENCES classification_terms(term_id) ON DELETE CASCADE,
    weight REAL NOT NULL DEFAULT 1 CHECK (weight > 0),
    is_primary INTEGER NOT NULL DEFAULT 0 CHECK (is_primary IN (0, 1)),
    rationale TEXT,
    source TEXT NOT NULL DEFAULT 'curation',
    UNIQUE (question_id, term_id)
);

CREATE TABLE IF NOT EXISTS answer_options (
    option_id INTEGER PRIMARY KEY,
    question_id INTEGER NOT NULL REFERENCES questions(question_id) ON DELETE CASCADE,
    option_text TEXT NOT NULL,
    option_kind TEXT NOT NULL CHECK (option_kind IN ('correct', 'distractor')),
    option_variant_no INTEGER,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    quality_status TEXT NOT NULL DEFAULT 'unmeasured'
        CHECK (quality_status IN ('unmeasured', 'functional', 'weak', 'retired')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS question_sources (
    question_source_id INTEGER PRIMARY KEY,
    question_id INTEGER NOT NULL REFERENCES questions(question_id) ON DELETE CASCADE,
    source_id INTEGER NOT NULL REFERENCES sources(source_id) ON DELETE CASCADE,
    citation_note TEXT,
    UNIQUE (question_id, source_id, citation_note)
);

CREATE TABLE IF NOT EXISTS study_sessions (
    session_id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    mode TEXT NOT NULL CHECK (mode IN ('global_random', 'filtered', 'review_errors', 'scheduled_review')),
    filters_json TEXT NOT NULL DEFAULT '{}',
    started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_at TEXT,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'paused', 'completed', 'abandoned'))
);

CREATE TABLE IF NOT EXISTS attempts (
    attempt_id INTEGER PRIMARY KEY,
    session_id INTEGER REFERENCES study_sessions(session_id) ON DELETE SET NULL,
    user_id INTEGER REFERENCES users(user_id) ON DELETE SET NULL,
    question_id INTEGER NOT NULL REFERENCES questions(question_id) ON DELETE CASCADE,
    shown_correct_option_id INTEGER REFERENCES answer_options(option_id) ON DELETE SET NULL,
    selected_option_id INTEGER REFERENCES answer_options(option_id) ON DELETE SET NULL,
    is_correct INTEGER NOT NULL CHECK (is_correct IN (0, 1)),
    confidence_level INTEGER CHECK (confidence_level BETWEEN 1 AND 5),
    time_seconds INTEGER CHECK (time_seconds IS NULL OR time_seconds >= 0),
    attempted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS attempt_options (
    attempt_option_id INTEGER PRIMARY KEY,
    attempt_id INTEGER NOT NULL REFERENCES attempts(attempt_id) ON DELETE CASCADE,
    option_id INTEGER NOT NULL REFERENCES answer_options(option_id) ON DELETE CASCADE,
    display_order INTEGER NOT NULL,
    was_selected INTEGER NOT NULL DEFAULT 0 CHECK (was_selected IN (0, 1)),
    UNIQUE (attempt_id, option_id),
    UNIQUE (attempt_id, display_order)
);

CREATE TABLE IF NOT EXISTS question_flags (
    flag_id INTEGER PRIMARY KEY,
    question_id INTEGER NOT NULL REFERENCES questions(question_id) ON DELETE CASCADE,
    user_id INTEGER REFERENCES users(user_id) ON DELETE SET NULL,
    flag_kind TEXT NOT NULL,
    note TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    resolved_at TEXT
);

CREATE TABLE IF NOT EXISTS user_question_status (
    user_id INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    question_id INTEGER NOT NULL REFERENCES questions(question_id) ON DELETE CASCADE,
    attempts_count INTEGER NOT NULL DEFAULT 0,
    correct_count INTEGER NOT NULL DEFAULT 0,
    last_attempted_at TEXT,
    mastery_score REAL NOT NULL DEFAULT 0,
    next_review_at TEXT,
    PRIMARY KEY (user_id, question_id)
);

CREATE TABLE IF NOT EXISTS import_batches (
    import_batch_id INTEGER PRIMARY KEY,
    source_system TEXT NOT NULL,
    source_path TEXT,
    source_hash TEXT,
    imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    row_count INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'started'
        CHECK (status IN ('started', 'completed', 'failed', 'validated'))
);

CREATE TABLE IF NOT EXISTS import_questions_raw (
    import_id INTEGER PRIMARY KEY,
    import_batch_id INTEGER REFERENCES import_batches(import_batch_id) ON DELETE SET NULL,
    question_uid TEXT,
    topic TEXT,
    subtopic TEXT,
    system_area TEXT,
    difficulty TEXT,
    question_type TEXT,
    stem TEXT,
    correct_1 TEXT,
    correct_2 TEXT,
    correct_3 TEXT,
    correct_4 TEXT,
    distractor_1 TEXT,
    distractor_2 TEXT,
    distractor_3 TEXT,
    distractor_4 TEXT,
    distractor_5 TEXT,
    distractor_6 TEXT,
    distractor_7 TEXT,
    distractor_8 TEXT,
    distractor_9 TEXT,
    distractor_10 TEXT,
    distractor_11 TEXT,
    explanation TEXT,
    teaching_point TEXT,
    source_1 TEXT,
    source_2 TEXT,
    source_3 TEXT,
    source_batch TEXT,
    source_rotation_id TEXT,
    relevance_score REAL,
    import_status TEXT NOT NULL DEFAULT 'draft'
        CHECK (import_status IN ('draft', 'ready', 'imported', 'rejected'))
);

CREATE INDEX IF NOT EXISTS ix_questions_topic ON questions(topic);
CREATE INDEX IF NOT EXISTS ix_questions_subtopic ON questions(subtopic);
CREATE INDEX IF NOT EXISTS ix_questions_system_area ON questions(system_area);
CREATE INDEX IF NOT EXISTS ix_questions_status ON questions(status);
CREATE INDEX IF NOT EXISTS ix_classification_terms_axis ON classification_terms(axis_id);
CREATE INDEX IF NOT EXISTS ix_classification_terms_parent ON classification_terms(parent_term_id);
CREATE INDEX IF NOT EXISTS ix_question_classifications_question ON question_classifications(question_id);
CREATE INDEX IF NOT EXISTS ix_question_classifications_term ON question_classifications(term_id);
CREATE INDEX IF NOT EXISTS ix_answer_options_question ON answer_options(question_id);
CREATE INDEX IF NOT EXISTS ix_answer_options_kind ON answer_options(option_kind);
CREATE INDEX IF NOT EXISTS ix_attempts_user_question ON attempts(user_id, question_id);
CREATE INDEX IF NOT EXISTS ix_attempts_attempted_at ON attempts(attempted_at);
CREATE INDEX IF NOT EXISTS ix_attempt_options_attempt ON attempt_options(attempt_id);

INSERT OR IGNORE INTO schema_migrations(version) VALUES ('001_initial_schema');

INSERT OR IGNORE INTO classification_axes(axis_code, axis_name, description) VALUES
    ('knowledge_domain', 'Campo de conocimiento', 'Disciplina base evaluada. Taxonomia abierta para ciencias de la salud.'),
    ('clinical_specialty', 'Especialidad o area clinica', 'Area profesional, clinica, quirurgica, diagnostica, comunitaria o academica desde la cual puede evaluarse la pregunta.'),
    ('organ_system', 'Sistema, organo o region', 'Sistema biologico, organo, region anatomica, proceso fisiologico o eje funcional principal.'),
    ('topic', 'Tema y subtema', 'Tema operativo usado para filtros finos de estudio.'),
    ('question_format', 'Formato de pregunta', 'Tipo pedagogico o evaluativo del reactivo.'),
    ('competency', 'Competencia evaluada', 'Competencia cognitiva, tecnica, clinica, academica o profesional evaluada por el reactivo.');
