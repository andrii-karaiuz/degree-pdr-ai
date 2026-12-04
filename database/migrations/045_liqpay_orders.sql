BEGIN;
CREATE TABLE liqpay_pro_order (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES learner_account(id),
    mode text NOT NULL CHECK (mode IN ('live','sandbox')),
    merchant text NOT NULL,
    amount numeric(10,2) NOT NULL CHECK (amount = 648),
    currency text NOT NULL CHECK (currency = 'UAH'),
    state text NOT NULL CHECK (state IN ('created','pending','paid','failed','reversed')),
    payment_id bigint CHECK (payment_id > 0),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    paid_at timestamptz,
    UNIQUE (mode, merchant, payment_id)
);
CREATE UNIQUE INDEX liqpay_open_order ON liqpay_pro_order(account_id,mode,merchant)
    WHERE state IN ('created','pending');
CREATE INDEX liqpay_account_history ON liqpay_pro_order(account_id,created_at DESC);
COMMIT;
