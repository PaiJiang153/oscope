CREATE TABLE IF NOT EXISTS sample (
    session TEXT NOT NULL, ts REAL NOT NULL, wall REAL NOT NULL,
    cpu_pct REAL, mem_avail_kib INTEGER, load1 REAL, psi_cpu10 REAL,
    psi_mem10 REAL, psi_io10 REAL, data TEXT NOT NULL,
    PRIMARY KEY (session, ts)
);
CREATE TABLE IF NOT EXISTS proc_sample (
    session TEXT NOT NULL, ts REAL NOT NULL, wall REAL NOT NULL,
    pid INTEGER NOT NULL, start_ticks INTEGER NOT NULL, comm TEXT NOT NULL,
    cpu_pct REAL, rss_kib INTEGER, rss_anon_kib INTEGER, fd_count INTEGER,
    run_delay_pct REAL, state TEXT NOT NULL, PRIMARY KEY (session, ts, pid)
);
CREATE INDEX IF NOT EXISTS proc_sample_wall ON proc_sample(wall);
CREATE INDEX IF NOT EXISTS proc_sample_session_ts ON proc_sample(session, ts);
CREATE TABLE IF NOT EXISTS proc_minute (
    session TEXT NOT NULL, minute INTEGER NOT NULL, wall REAL NOT NULL,
    pid INTEGER NOT NULL, start_ticks INTEGER NOT NULL, comm TEXT NOT NULL,
    observations INTEGER NOT NULL, avg_cpu_pct REAL, peak_rss_kib INTEGER,
    peak_anon_kib INTEGER, peak_fd_count INTEGER, avg_run_delay_pct REAL,
    PRIMARY KEY (session, minute, pid, start_ticks)
);
CREATE TABLE IF NOT EXISTS signal (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session TEXT NOT NULL, ts REAL NOT NULL, wall REAL NOT NULL,
    algorithm TEXT NOT NULL, field TEXT NOT NULL, value REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS signal_session_ts ON signal(session, ts);
CREATE TABLE IF NOT EXISTS alarm (
    id TEXT PRIMARY KEY, ts REAL NOT NULL, pid INTEGER, comm TEXT,
    type TEXT NOT NULL, severity TEXT NOT NULL, confidence REAL NOT NULL,
    conclusion TEXT NOT NULL, evidence_json TEXT NOT NULL, suggest_json TEXT NOT NULL,
    data TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS alarm_ts ON alarm(ts DESC);
CREATE TABLE IF NOT EXISTS lab_run (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, started REAL NOT NULL, ended REAL,
    cgroup TEXT, exit_code INTEGER, note TEXT, data TEXT NOT NULL
);
