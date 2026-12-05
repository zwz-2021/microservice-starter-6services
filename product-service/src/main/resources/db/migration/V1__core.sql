CREATE TABLE products (
 id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
 name VARCHAR(120) NOT NULL,
 description VARCHAR(2000) NOT NULL,
 unit_price DECIMAL(8,2) NOT NULL CHECK (unit_price BETWEEN 0.01 AND 999999.99),
 currency CHAR(3) NOT NULL CHECK (currency = 'CNY'),
 status VARCHAR(32) NOT NULL CHECK (status IN ('DRAFT','ON_SALE','OFF_SALE')),
 version BIGINT NOT NULL DEFAULT 0 CHECK (version BETWEEN 0 AND 9007199254740991),
 created_at DATETIME(6) NOT NULL,
 updated_at DATETIME(6) NOT NULL,
 INDEX ix_products_status_id (status,id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
