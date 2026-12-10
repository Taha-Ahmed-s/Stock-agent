-- Append-only observations of the eligible ticker universe collected by this application.
-- These rows describe observed membership from collection start, not reconstructed historical membership.
CREATE TABLE IF NOT EXISTS universe_snapshots (
  id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
  as_of_date DATE NOT NULL,
  retrieved_at DATETIME NOT NULL,
  source VARCHAR(128) NOT NULL,
  filter_version VARCHAR(64) NOT NULL,
  symbol_count INT NOT NULL,
  symbols_sha256 CHAR(64) NOT NULL,
  UNIQUE KEY uq_universe_snapshot (as_of_date, source, filter_version, symbols_sha256),
  KEY ix_universe_snapshot_date (as_of_date, retrieved_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS universe_snapshot_symbols (
  snapshot_id BIGINT NOT NULL,
  ticker VARCHAR(16) NOT NULL,
  PRIMARY KEY (snapshot_id, ticker),
  KEY ix_universe_symbol_ticker (ticker, snapshot_id),
  CONSTRAINT fk_universe_symbol_snapshot
    FOREIGN KEY (snapshot_id) REFERENCES universe_snapshots(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
