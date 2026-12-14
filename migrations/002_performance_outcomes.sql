-- Forward outcomes are immutable per prediction; corrections require an explicit future migration.
CREATE TABLE IF NOT EXISTS performance_outcomes (
  id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
  opportunity_id BIGINT NOT NULL,
  ticker VARCHAR(16) NOT NULL,
  prediction_asof DATETIME NOT NULL,
  status VARCHAR(24) NOT NULL,
  entry_date DATE NULL,
  exit_date DATE NULL,
  entry_price DOUBLE NULL,
  exit_price DOUBLE NULL,
  benchmark_ticker VARCHAR(16) NULL,
  benchmark_entry_price DOUBLE NULL,
  benchmark_exit_price DOUBLE NULL,
  stock_return DOUBLE NULL,
  benchmark_return DOUBLE NULL,
  excess_return DOUBLE NULL,
  cost_adjusted_return DOUBLE NULL,
  cost_adjusted_excess_return DOUBLE NULL,
  horizon_sessions INT NULL,
  price_source VARCHAR(128) NULL,
  reason VARCHAR(512) NULL,
  retrieved_at DATETIME NOT NULL,
  UNIQUE KEY uq_performance_opportunity (opportunity_id),
  KEY ix_performance_ticker_exit (ticker, exit_date),
  KEY ix_performance_decision_status (status, prediction_asof),
  CONSTRAINT fk_performance_opportunity
    FOREIGN KEY (opportunity_id) REFERENCES opportunities(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
