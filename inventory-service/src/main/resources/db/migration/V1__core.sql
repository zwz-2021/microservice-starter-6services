CREATE TABLE stocks (
 product_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
 available_qty BIGINT NOT NULL CHECK (available_qty BETWEEN 0 AND 1000000000000),
 reserved_qty BIGINT NOT NULL DEFAULT 0 CHECK (reserved_qty BETWEEN 0 AND 1000000000000),
 sold_qty BIGINT NOT NULL DEFAULT 0 CHECK (sold_qty BETWEEN 0 AND 1000000000000),
 version BIGINT NOT NULL DEFAULT 0 CHECK (version BETWEEN 0 AND 9007199254740991),
 created_at DATETIME(6) NOT NULL,
 updated_at DATETIME(6) NOT NULL,
 CHECK (available_qty + reserved_qty + sold_qty <= 1000000000000)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE stock_adjustments (
 id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
 product_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
 actor_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
 kind VARCHAR(32) NOT NULL CHECK (kind IN ('INITIAL','ADJUSTMENT')),
 request_key VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
 request_hash CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
 delta BIGINT NOT NULL,
 reason VARCHAR(200) NOT NULL,
 created_at DATETIME(6) NOT NULL,
 CONSTRAINT fk_adjustment_stock FOREIGN KEY (product_id) REFERENCES stocks(product_id),
 UNIQUE KEY uq_adjustment_request (actor_id,product_id,kind,request_key),
 INDEX ix_adjustment_product_created (product_id,created_at),
 CHECK ((kind='INITIAL' AND delta BETWEEN 0 AND 1000000000) OR (kind='ADJUSTMENT' AND delta<>0 AND delta BETWEEN -1000000000000 AND 1000000000000))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE reservations (
 id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
 order_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
 reserve_key VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NULL,
 reserve_request_hash CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NULL,
 status VARCHAR(32) NOT NULL CHECK (status IN ('RESERVED','CONFIRMED','RELEASED','EXPIRED')),
 expires_at DATETIME(6) NULL,
 terminal_reason VARCHAR(32) NULL CHECK (terminal_reason IN ('CANCELLED','EXPIRED','PAYMENT_FAILED','CREATE_FAILED')),
 version BIGINT NOT NULL DEFAULT 0 CHECK (version BETWEEN 0 AND 9007199254740991),
 created_at DATETIME(6) NOT NULL,
 updated_at DATETIME(6) NOT NULL,
 UNIQUE KEY uq_reservation_order (order_id),
 UNIQUE KEY uq_reservation_key (reserve_key),
 INDEX ix_reservation_expiry (status,expires_at),
 CHECK ((reserve_key IS NULL AND reserve_request_hash IS NULL AND expires_at IS NULL AND status IN ('RELEASED','EXPIRED')) OR (reserve_key IS NOT NULL AND reserve_request_hash IS NOT NULL AND expires_at IS NOT NULL)),
 CHECK ((status IN ('RESERVED','CONFIRMED') AND terminal_reason IS NULL) OR (status IN ('RELEASED','EXPIRED') AND terminal_reason IS NOT NULL))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE reservation_items (
 reservation_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
 product_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
 quantity INT NOT NULL CHECK (quantity BETWEEN 1 AND 999),
 PRIMARY KEY (reservation_id,product_id),
 CONSTRAINT fk_item_reservation FOREIGN KEY (reservation_id) REFERENCES reservations(id),
 CONSTRAINT fk_item_stock FOREIGN KEY (product_id) REFERENCES stocks(product_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
