SET XACT_ABORT ON;
BEGIN TRANSACTION;

IF EXISTS (SELECT 1 FROM dbo.customers)
   OR EXISTS (SELECT 1 FROM dbo.accounts)
   OR EXISTS (SELECT 1 FROM dbo.loan_applications)
BEGIN
    ROLLBACK;
    THROW 51001, 'Fixture requires empty test tables; no existing records will be overwritten.', 1;
END;

INSERT INTO dbo.customers
    (id, name, email, phone, address, risk_level, created_by, created_at)
VALUES
    ('10002', 'Synthetic Remote MCP Customer', 'synthetic@example.invalid',
     '0000000000', 'Isolated test environment', 'low', 'fixture', '2026-10-17T00:00:00+00:00');

INSERT INTO dbo.accounts
    (id, customer_id, account_type, balance, status, created_by, created_at)
VALUES
    ('001400100000001', '10002', 'loan', 1500000, 'active', 'fixture', '2026-10-17T00:00:00+00:00');

INSERT INTO dbo.loan_applications
    (id, customer_id, amount, purpose, loan_account_id, status, created_by, created_at)
VALUES
    ('LOAN-2B-001', '10002', 1500000, 'Synthetic remote authorization check',
     '001400100000001', 'approved', 'fixture', '2026-10-17T00:00:00+00:00');

COMMIT;