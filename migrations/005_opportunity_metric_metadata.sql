-- Explicitly version the meaning of the legacy expected_return value.
-- Existing rows remain NULL and are not rewritten or reinterpreted.
ALTER TABLE opportunities
  ADD COLUMN return_metric VARCHAR(96) NULL AFTER expected_return,
  ADD COLUMN analysis_version VARCHAR(64) NULL AFTER return_metric;
