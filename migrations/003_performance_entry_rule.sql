-- Record the exact forward-test entry convention for auditability.
ALTER TABLE performance_outcomes
  ADD COLUMN entry_rule VARCHAR(191) NULL AFTER price_source;
