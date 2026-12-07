-- схема Cloudflare D1 для статистики визитов
CREATE TABLE IF NOT EXISTS visits (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts INTEGER NOT NULL,
  ip TEXT,
  country TEXT,
  city TEXT,
  region TEXT,
  asn_org TEXT,
  path TEXT,
  ref TEXT,
  lang TEXT,
  tz TEXT,
  screen TEXT,
  viewport TEXT,
  dpr REAL,
  touch INTEGER,
  cores INTEGER,
  mem INTEGER,
  ua TEXT,
  vid TEXT,
  colo TEXT
);
CREATE INDEX IF NOT EXISTS idx_visits_ts ON visits(ts);
CREATE INDEX IF NOT EXISTS idx_visits_ip ON visits(ip);
