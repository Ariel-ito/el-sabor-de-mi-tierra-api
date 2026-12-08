-- Permanent capital, temporary financing and profit distributions are distinct.
-- No historical movement is reclassified and no debt is inferred from invoices.
INSERT INTO "FinanceCategory" ("id", "name", "kind", "systemKey", "inResult") VALUES
  (gen_random_uuid(), 'Adelanto temporal de socio', 'INCOME', 'OWNER_ADVANCE', false),
  (gen_random_uuid(), 'Devolución de adelanto a socio', 'EXPENSE', 'OWNER_REPAYMENT', false)
ON CONFLICT ("systemKey") DO NOTHING;
