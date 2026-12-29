CREATE TABLE IF NOT EXISTS account (
  id       BIGINT PRIMARY KEY,
  owner    VARCHAR(100)   NOT NULL,
  balance  NUMERIC(19, 2) NOT NULL,
  currency CHAR(3)        NOT NULL
);
