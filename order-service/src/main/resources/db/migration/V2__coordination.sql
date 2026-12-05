CREATE TABLE order_operations (
 id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
 order_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
 user_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
 action VARCHAR(16) NOT NULL,
 operation_key VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
 request_hash CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
 result_code VARCHAR(64) NULL,
 created_at DATETIME(6) NOT NULL,
 UNIQUE KEY uq_order_operation(user_id,order_id,action,operation_key),
 FOREIGN KEY(order_id) REFERENCES orders(id),
 CONSTRAINT ck_order_operation CHECK(action IN ('PAY','CANCEL'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE TABLE coordination_tasks (
 id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
 order_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
 action VARCHAR(32) NOT NULL,
 payload_json JSON NOT NULL,
 request_hash CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
 status VARCHAR(16) NOT NULL,
 attempts INT NOT NULL DEFAULT 0,
 next_attempt_at DATETIME(6) NOT NULL,
 lease_until DATETIME(6) NULL,
 last_error_code VARCHAR(64) NULL,
 created_at DATETIME(6) NOT NULL,
 updated_at DATETIME(6) NOT NULL,
 UNIQUE KEY uq_order_task(order_id,action),
 INDEX ix_task_due(status,next_attempt_at,lease_until),
 FOREIGN KEY(order_id) REFERENCES orders(id),
 CONSTRAINT ck_task_status CHECK(status IN ('PENDING','RUNNING','DONE')),
 CONSTRAINT ck_task_action CHECK(action IN ('BUILD_SNAPSHOT','RESERVE','SUBMIT_PAYMENT','QUERY_PAYMENT','CLOSE_PAYMENT','CONFIRM_STOCK','RELEASE_STOCK','CLEANUP_CART')),
 CONSTRAINT ck_task_attempt CHECK(attempts>=0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
