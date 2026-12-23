CREATE TABLE IF NOT EXISTS pm_writer (
  id INT PRIMARY KEY
);
INSERT INTO pm_writer (id) VALUES (1) ON DUPLICATE KEY UPDATE id=1;

CREATE TABLE IF NOT EXISTS pm_batches (
  event_id VARCHAR(80) PRIMARY KEY,
  payload_hash CHAR(64) NOT NULL,
  response TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pm_samples (
  id INTEGER PRIMARY KEY AUTO_INCREMENT,
  machine VARCHAR(50) NOT NULL,
  sensor VARCHAR(50) NOT NULL,
  unit VARCHAR(20) NOT NULL,
  ts CHAR(24) NOT NULL,
  metric DOUBLE NOT NULL,
  reason VARCHAR(30) NOT NULL,
  severity VARCHAR(12),
  baseline DOUBLE,
  z DOUBLE,
  INDEX sample_stream (machine,sensor,id)
);

CREATE TABLE IF NOT EXISTS pm_incidents (
  id INTEGER PRIMARY KEY AUTO_INCREMENT,
  machine VARCHAR(50) NOT NULL,
  sensor VARCHAR(50) NOT NULL,
  opened CHAR(24) NOT NULL,
  last_seen CHAR(24) NOT NULL,
  severity VARCHAR(12) NOT NULL,
  hits INT NOT NULL,
  status VARCHAR(16) NOT NULL,
  resolved CHAR(24),
  sample_id INT NOT NULL REFERENCES pm_samples(id),
  INDEX incident_stream (machine,sensor,status)
);

CREATE TABLE IF NOT EXISTS pm_alerts (
  id INTEGER PRIMARY KEY AUTO_INCREMENT,
  incident_id INT NOT NULL REFERENCES pm_incidents(id),
  message VARCHAR(512) NOT NULL,
  lease CHAR(32),
  available BIGINT NOT NULL,
  attempts INT NOT NULL DEFAULT 0,
  sent CHAR(24)
);
