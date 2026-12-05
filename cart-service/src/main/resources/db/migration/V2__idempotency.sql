CREATE TABLE api_dedup (
 actor_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
 action VARCHAR(200) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
 idempotency_key VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
 request_hash CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
 resource_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NULL,
 result_json JSON NULL,
 response_status INT NOT NULL,
 created_at DATETIME(6) NOT NULL,
 PRIMARY KEY (actor_id,action,idempotency_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE checkout_cleanups (
 order_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
 user_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
 request_hash CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
 removed_json JSON NOT NULL,
 skipped_json JSON NOT NULL,
 resulting_cart_version BIGINT NULL CHECK (resulting_cart_version BETWEEN 0 AND 9007199254740991),
 created_at DATETIME(6) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
