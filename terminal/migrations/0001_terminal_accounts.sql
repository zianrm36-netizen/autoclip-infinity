CREATE TABLE IF NOT EXISTS terminal_users (
 id TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE,
 password_salt TEXT NOT NULL, password_verifier TEXT NOT NULL,
 password_iterations INTEGER NOT NULL, disabled INTEGER NOT NULL DEFAULT 0 CHECK(disabled IN(0,1)),
 created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS terminal_sessions (
 id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES terminal_users(id),
 token_hash TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL, expires_at TEXT NOT NULL, revoked_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_terminal_sessions_user ON terminal_sessions(user_id,expires_at);
CREATE TABLE IF NOT EXISTS terminal_login_attempts (
 id TEXT PRIMARY KEY, ip_hash TEXT NOT NULL, username_hash TEXT NOT NULL, attempted_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_terminal_login_attempts_ip ON terminal_login_attempts(ip_hash,attempted_at);
CREATE INDEX IF NOT EXISTS idx_terminal_login_attempts_user ON terminal_login_attempts(username_hash,attempted_at);
CREATE TABLE IF NOT EXISTS terminal_chat_messages (
 id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES terminal_users(id),
 role TEXT NOT NULL CHECK(role IN('user','assistant')), content TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_terminal_chat_history ON terminal_chat_messages(user_id,created_at DESC);

CREATE TABLE IF NOT EXISTS terminal_bootstrap_lock (
 id TEXT PRIMARY KEY CHECK(id='owner'),
 created_at TEXT NOT NULL
);
