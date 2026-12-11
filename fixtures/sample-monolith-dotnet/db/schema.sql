CREATE TABLE customers (
  id VARCHAR(20) PRIMARY KEY,
  name VARCHAR(100) NOT NULL,
  balance DECIMAL(12, 2) NOT NULL DEFAULT 0,
  last_order_at TIMESTAMP NULL
);

CREATE TABLE orders (
  id VARCHAR(20) PRIMARY KEY,
  customer_id VARCHAR(20) NOT NULL REFERENCES customers (id),
  placed_at TIMESTAMP NOT NULL
);

CREATE TABLE order_lines (
  order_id VARCHAR(20) NOT NULL REFERENCES orders (id),
  sku VARCHAR(20) NOT NULL,
  quantity INT NOT NULL,
  unit_price DECIMAL(12, 2) NOT NULL
);

CREATE TABLE invoices (
  id VARCHAR(20) PRIMARY KEY,
  order_id VARCHAR(20) NOT NULL REFERENCES orders (id),
  net DECIMAL(12, 2) NOT NULL,
  vat DECIMAL(12, 2) NOT NULL
);

CREATE TABLE products (
  sku VARCHAR(20) PRIMARY KEY,
  name VARCHAR(100) NOT NULL
);

CREATE TABLE stock (
  sku VARCHAR(20) PRIMARY KEY REFERENCES products (sku),
  on_hand INT NOT NULL
);
