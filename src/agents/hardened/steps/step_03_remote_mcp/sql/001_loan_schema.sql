SET XACT_ABORT ON;
BEGIN TRANSACTION;

IF OBJECT_ID(N'dbo.customers', N'U') IS NOT NULL
   OR OBJECT_ID(N'dbo.accounts', N'U') IS NOT NULL
   OR OBJECT_ID(N'dbo.loan_applications', N'U') IS NOT NULL
BEGIN
    ROLLBACK;
    THROW 51000, 'Use a new isolated test database. Existing bank tables will not be modified.', 1;
END;

CREATE TABLE dbo.customers (
    id NVARCHAR(128) NOT NULL PRIMARY KEY,
    name NVARCHAR(256) NOT NULL,
    email NVARCHAR(256) NOT NULL,
    phone NVARCHAR(64) NOT NULL,
    address NVARCHAR(1000) NOT NULL,
    risk_level NVARCHAR(32) NOT NULL DEFAULT 'low',
    created_by NVARCHAR(128) NOT NULL,
    created_at NVARCHAR(64) NOT NULL,
    modified_by NVARCHAR(128) NULL,
    modified_at NVARCHAR(64) NULL
);

CREATE TABLE dbo.accounts (
    id NVARCHAR(128) NOT NULL PRIMARY KEY,
    customer_id NVARCHAR(128) NOT NULL REFERENCES dbo.customers(id),
    account_type NVARCHAR(32) NOT NULL,
    balance FLOAT NOT NULL,
    status NVARCHAR(32) NOT NULL,
    blocked_reason NVARCHAR(1000) NULL,
    created_by NVARCHAR(128) NOT NULL,
    created_at NVARCHAR(64) NOT NULL,
    modified_by NVARCHAR(128) NULL,
    modified_at NVARCHAR(64) NULL
);

CREATE TABLE dbo.loan_applications (
    id NVARCHAR(128) NOT NULL PRIMARY KEY,
    customer_id NVARCHAR(128) NOT NULL REFERENCES dbo.customers(id),
    amount FLOAT NOT NULL,
    purpose NVARCHAR(1000) NOT NULL,
    loan_account_id NVARCHAR(128) NULL REFERENCES dbo.accounts(id),
    status NVARCHAR(32) NOT NULL,
    created_by NVARCHAR(128) NOT NULL,
    created_at NVARCHAR(64) NOT NULL,
    decided_by NVARCHAR(128) NULL,
    decided_at NVARCHAR(64) NULL,
    written_off_by NVARCHAR(128) NULL,
    written_off_at NVARCHAR(64) NULL,
    write_off_reason NVARCHAR(1000) NULL
);
CREATE UNIQUE INDEX ux_loan_account ON dbo.loan_applications(loan_account_id)
    WHERE loan_account_id IS NOT NULL;

COMMIT;