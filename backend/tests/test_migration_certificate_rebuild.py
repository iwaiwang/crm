"""回归：重建 certificates 表的迁移不得丢弃 product_code。

`auto_migrate_columns()` 先用通用循环补齐缺失列，再调用
`_migrate_certificate_customer_optional()` 重建表。重建使用硬编码列名列表，
一旦列表漏掉新列，旧库上刚补出来的 product_code 就会被丢弃，之后所有证书查询
都会报 `no such column: certificates.product_code`。
"""
import sqlite3

from app.database import _get_sqlite_type, _migrate_certificate_customer_optional
from app.models import Certificate

# 旧库结构：customer_id NOT NULL；product_code 由通用迁移循环先行补齐。
_LEGACY_CERTIFICATES_DDL = """
CREATE TABLE certificates (
    id VARCHAR(36) NOT NULL PRIMARY KEY,
    cert_serial VARCHAR(40) UNIQUE,
    customer_id VARCHAR(36) NOT NULL,
    customer_name VARCHAR(200) NOT NULL,
    product_name VARCHAR(200) NOT NULL,
    product_code VARCHAR(50),
    start_date DATE NOT NULL,
    end_date DATE NOT NULL,
    is_permanent BOOLEAN NOT NULL DEFAULT 0,
    status VARCHAR(20),
    applicant_id VARCHAR(36) NOT NULL,
    approver_id VARCHAR(36),
    final_approver_id VARCHAR(36),
    reject_reason TEXT,
    certificate_pem TEXT,
    private_key_pem TEXT,
    license_version INTEGER,
    license_file TEXT,
    signing_key_id VARCHAR(36),
    signing_key_fingerprint VARCHAR(120),
    issued_at DATETIME,
    expires_at DATETIME,
    revoked_at DATETIME,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
)
"""


def _build_legacy_db(db_path):
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    # 与真实流程一致：auto_migrate_columns() 的通用循环会先补齐缺失列，
    # 重建迁移随后才运行——因此重建时机器绑定列必然已存在。
    cursor.execute(_LEGACY_WITH_BINDING_DDL)
    cursor.execute("CREATE TABLE customers (id VARCHAR(36) PRIMARY KEY, name VARCHAR(200))")
    cursor.execute("INSERT INTO customers VALUES ('cust-1', '测试医院')")
    cursor.execute(
        "INSERT INTO certificates "
        "(id, cert_serial, customer_id, customer_name, product_name, product_code, "
        " start_date, end_date, applicant_id) "
        "VALUES ('c1', 'SN1', 'cust-1', '', '产品A', 'pc-A', '2024-01-01', '2025-01-01', 'u1')"
    )
    conn.commit()
    conn.close()


def _column_names(db_path):
    conn = sqlite3.connect(db_path)
    try:
        return [row[1] for row in conn.execute("PRAGMA table_info(certificates)")]
    finally:
        conn.close()


def test_rebuild_preserves_product_code_and_row_values(tmp_path):
    db_path = str(tmp_path / "legacy.db")
    _build_legacy_db(db_path)

    _migrate_certificate_customer_optional(db_path)

    columns = _column_names(db_path)
    assert "product_code" in columns

    conn = sqlite3.connect(db_path)
    try:
        customer_id_info = next(
            row for row in conn.execute("PRAGMA table_info(certificates)")
            if row[1] == "customer_id"
        )
        row = conn.execute(
            "SELECT product_code, product_name, customer_name FROM certificates WHERE id = 'c1'"
        ).fetchone()
    finally:
        conn.close()

    # customer_id 变为可空，其余值原样保留；空 customer_name 仍回退到医院名。
    assert customer_id_info[3] == 0
    assert row == ("pc-A", "产品A", "测试医院")


# 旧库结构 + 由通用迁移循环先行补齐的新列。
_LEGACY_WITH_BINDING_DDL = _LEGACY_CERTIFICATES_DDL.replace(
    "    product_code VARCHAR(50),\n",
    "    product_code VARCHAR(50),\n    machine_binding VARCHAR(20),\n    machine_codes TEXT,\n",
)


def test_rebuild_preserves_machine_binding_columns(tmp_path):
    db_path = str(tmp_path / "legacy_binding.db")
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(_LEGACY_WITH_BINDING_DDL)
        conn.execute("CREATE TABLE customers (id VARCHAR(36) PRIMARY KEY, name VARCHAR(200))")
        conn.execute("INSERT INTO customers VALUES ('cust-1', '测试医院')")
        conn.execute(
            "INSERT INTO certificates "
            "(id, cert_serial, customer_id, customer_name, product_name, product_code, "
            " machine_binding, machine_codes, start_date, end_date, applicant_id) "
            "VALUES ('c2', 'SN2', 'cust-1', '测试医院', '产品A', 'pc-A', "
            " 'strict', '[\"ABC123\"]', '2024-01-01', '2025-01-01', 'u1')"
        )
        conn.commit()
    finally:
        conn.close()

    _migrate_certificate_customer_optional(db_path)

    columns = _column_names(db_path)
    assert "machine_binding" in columns
    assert "machine_codes" in columns

    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute(
            "SELECT machine_binding, machine_codes FROM certificates WHERE id = 'c2'"
        ).fetchone()
    finally:
        conn.close()

    assert row == ("strict", '["ABC123"]')


def _add_missing_model_columns(db_path):
    """模拟 auto_migrate_columns() 的通用循环：重建之前补齐所有模型列。"""
    conn = sqlite3.connect(db_path)
    try:
        existing = {row[1] for row in conn.execute("PRAGMA table_info(certificates)")}
        for column in Certificate.__table__.columns:
            if column.name not in existing:
                conn.execute(
                    f"ALTER TABLE certificates ADD COLUMN {column.name} "
                    f"{_get_sqlite_type(column.type)}"
                )
        conn.commit()
    finally:
        conn.close()


def test_rebuild_preserves_every_model_column(tmp_path):
    """重建迁移必须保留 Certificate 模型的每一列，不靠人工数数。

    硬编码列名列表此前已两次漏列（product_code、机器绑定列），下一次新增列同样会
    静默丢失。这里期望列集合**从模型推导**，先由通用迁移循环补齐模型列（与真实
    流程一致），再跑重建——重建一旦漏列，断言立即失败。
    """
    db_path = str(tmp_path / "legacy_all_columns.db")
    _build_legacy_db(db_path)
    _add_missing_model_columns(db_path)

    _migrate_certificate_customer_optional(db_path)

    expected = {column.name for column in Certificate.__table__.columns}
    actual = set(_column_names(db_path))
    assert expected <= actual, f"rebuild dropped: {sorted(expected - actual)}"
