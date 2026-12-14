-- Initial schema. Works on MySQL 8 and MariaDB (XAMPP).
CREATE TABLE IF NOT EXISTS raw_documents (
  id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
  source VARCHAR(191) NOT NULL,
  url TEXT NOT NULL,
  url_sha256 CHAR(64) NOT NULL,
  published_at VARCHAR(100) NULL,
  retrieved_at DATETIME NOT NULL,
  title TEXT NOT NULL,
  body LONGTEXT NOT NULL,
  body_sha256 CHAR(64) NOT NULL,
  verification_status VARCHAR(64) NOT NULL,
  UNIQUE KEY uq_doc (source, url_sha256, body_sha256),
  KEY ix_doc_retrieved (retrieved_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS prices (
  id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
  ticker VARCHAR(16) NOT NULL,
  price_date DATE NOT NULL,
  open_price DOUBLE NULL,
  high_price DOUBLE NULL,
  low_price DOUBLE NULL,
  close_price DOUBLE NULL,
  adj_close DOUBLE NULL,
  volume DOUBLE NULL,
  source VARCHAR(100) NOT NULL,
  retrieved_at DATETIME NOT NULL,
  UNIQUE KEY uq_price (ticker, price_date, source)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS opportunities (
  id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
  ticker VARCHAR(16) NOT NULL,
  asof DATETIME NOT NULL,
  probability DOUBLE NULL,
  expected_return DOUBLE NULL,
  risk_score DOUBLE NULL,
  decision VARCHAR(32) NOT NULL,
  explanation TEXT NOT NULL,
  evidence_json LONGTEXT NOT NULL,
  KEY ix_opp_prob (probability),
  KEY ix_opp_ticker (ticker, asof)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS model_runs (
  id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
  created_at DATETIME NOT NULL,
  status VARCHAR(32) NOT NULL,
  metrics_json TEXT NOT NULL,
  note TEXT NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
