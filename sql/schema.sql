CREATE TABLE IF NOT EXISTS readings (
  id INT AUTO_INCREMENT PRIMARY KEY,
  machine_id VARCHAR(50) NOT NULL,
  sensor_type VARCHAR(50) NOT NULL,
  value DOUBLE NOT NULL,
  unit VARCHAR(20),
  ts DATETIME NOT NULL
);

CREATE INDEX idx_readings_machine_sensor_ts
ON readings (machine_id, sensor_type, ts);

CREATE TABLE IF NOT EXISTS tickets (
  ticket_id INT AUTO_INCREMENT PRIMARY KEY,
  machine_id VARCHAR(50) NOT NULL,
  sensor_type VARCHAR(50) NOT NULL,
  detected_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  severity VARCHAR(20),
  metric_value DOUBLE,
  metric_window_mean DOUBLE,
  metric_window_std DOUBLE,
  status VARCHAR(20) DEFAULT 'open',
  notes TEXT,
  resolved_at DATETIME
);
