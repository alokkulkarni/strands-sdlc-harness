CREATE TABLE orders (
  id BIGINT PRIMARY KEY,
  item VARCHAR(100) NOT NULL,
  customer_id BIGINT
);
