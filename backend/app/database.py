import os
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import declarative_base
from app.config import settings

# 确保 data 目录存在
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "..", "data")
os.makedirs(DATA_DIR, exist_ok=True)

# 使用绝对路径的数据库 URL
DATABASE_URL = f"sqlite+aiosqlite:///{os.path.join(DATA_DIR, 'crm.db')}"

# 创建异步数据库引擎
engine = create_async_engine(
    DATABASE_URL,
    echo=settings.DEBUG,
    future=True,
)

# 创建会话工厂
async_session_maker = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False,
)

# 创建基类
Base = declarative_base()


async def get_db() -> AsyncSession:
    """获取数据库会话依赖"""
    async with async_session_maker() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


async def init_db():
    """初始化数据库，创建所有表"""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # 自动迁移：添加缺失的列
    await auto_migrate_columns()


async def auto_migrate_columns():
    """自动检测并添加缺失的数据库列"""
    import sqlite3
    from sqlalchemy import inspect

    db_path = os.path.join(DATA_DIR, 'crm.db')

    # 特殊迁移：将 customers 表的旧联系人字段迁移到 customer_contacts 表
    _migrate_customer_contacts(db_path)

    # 获取所有模型类
    models = Base.registry._class_registry.values()

    for model in models:
        if not hasattr(model, '__tablename__'):
            continue

        table_name = model.__tablename__

        # 获取模型中定义的所有列
        model_columns = {}
        for column in model.__table__.columns:
            model_columns[column.name] = column

        # 获取数据库中现有的列
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        cursor.execute(f"PRAGMA table_info({table_name})")
        existing_columns = {row[1] for row in cursor.fetchall()}
        conn.close()

        # 添加缺失的列
        for col_name, column in model_columns.items():
            if col_name not in existing_columns:
                col_type = _get_sqlite_type(column.type)
                print(f"[MIGRATE] Adding column {col_name} to {table_name}")
                conn = sqlite3.connect(db_path)
                cursor = conn.cursor()
                cursor.execute(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_type}")
                conn.commit()
                conn.close()

    # certificates.customer_id 旧表为 NOT NULL；重建一次以支持手动医院名称。
    _migrate_certificate_customer_optional(db_path)


def _migrate_certificate_customer_optional(db_path):
    """允许证书不关联 customers，并为历史记录保存医院名称快照。"""
    import sqlite3

    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute("PRAGMA table_info(certificates)")
    table_info = cursor.fetchall()
    customer_id_info = next((row for row in table_info if row[1] == "customer_id"), None)
    if not customer_id_info or customer_id_info[3] == 0:
        conn.close()
        return

    print("[MIGRATE] Making certificates.customer_id optional and preserving hospital names")
    try:
        cursor.execute("PRAGMA foreign_keys = OFF")
        cursor.execute("BEGIN IMMEDIATE")
        cursor.execute("""
            CREATE TABLE certificates_new (
                id VARCHAR(36) NOT NULL PRIMARY KEY,
                cert_serial VARCHAR(40) UNIQUE,
                customer_id VARCHAR(36),
                customer_name VARCHAR(200) NOT NULL,
                product_name VARCHAR(200) NOT NULL,
                product_code VARCHAR(50),
                machine_binding VARCHAR(20),
                machine_codes TEXT,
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
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(customer_id) REFERENCES customers(id),
                FOREIGN KEY(applicant_id) REFERENCES users(id),
                FOREIGN KEY(approver_id) REFERENCES users(id),
                FOREIGN KEY(final_approver_id) REFERENCES users(id)
            )
        """)
        cursor.execute("""
            INSERT INTO certificates_new (
                id, cert_serial, customer_id, customer_name, product_name,
                product_code, machine_binding, machine_codes,
                start_date, end_date, is_permanent, status, applicant_id,
                approver_id, final_approver_id, reject_reason, certificate_pem,
                private_key_pem, license_version, license_file, signing_key_id,
                signing_key_fingerprint, issued_at, expires_at, revoked_at,
                created_at, updated_at
            )
            SELECT
                c.id, c.cert_serial, c.customer_id,
                COALESCE(NULLIF(TRIM(c.customer_name), ''),
                    (SELECT name FROM customers WHERE id = c.customer_id), ''),
                c.product_name, c.product_code, c.machine_binding, c.machine_codes,
                c.start_date, c.end_date,
                COALESCE(c.is_permanent, 0), c.status, c.applicant_id,
                c.approver_id, c.final_approver_id, c.reject_reason,
                c.certificate_pem, c.private_key_pem, c.license_version,
                c.license_file, c.signing_key_id, c.signing_key_fingerprint,
                c.issued_at, c.expires_at, c.revoked_at, c.created_at, c.updated_at
            FROM certificates c
        """)
        cursor.execute("DROP TABLE certificates")
        cursor.execute("ALTER TABLE certificates_new RENAME TO certificates")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        cursor.execute("PRAGMA foreign_keys = ON")
        conn.close()


def _migrate_customer_contacts(db_path):
    """将 customers 表上的旧 contact/phone/email 列迁移到 customer_contacts 表"""
    import sqlite3
    import uuid

    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    # 检查旧列是否存在
    cursor.execute("PRAGMA table_info(customers)")
    existing_cols = {row[1] for row in cursor.fetchall()}
    conn.close()

    if "contact" not in existing_cols:
        return  # 已迁移过，跳过

    print("[MIGRATE] Moving customer contact fields to customer_contacts table...")
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    # 创建 customer_contacts 表（如果不存在）
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='customer_contacts'")
    if not cursor.fetchone():
        cursor.execute("""
            CREATE TABLE customer_contacts (
                id VARCHAR(36) PRIMARY KEY,
                customer_id VARCHAR(36) NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
                name VARCHAR(100) NOT NULL,
                phone VARCHAR(50),
                email VARCHAR(100),
                position VARCHAR(100),
                is_primary BOOLEAN DEFAULT 0,
                remark TEXT,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
            )
        """)

    # 迁移数据
    cursor.execute("SELECT id, name, contact, phone, email FROM customers WHERE contact IS NOT NULL AND contact != ''")
    rows = cursor.fetchall()
    for row in rows:
        customer_id, customer_name, contact, phone, email = row
        contact_id = str(uuid.uuid4())
        cursor.execute(
            "INSERT INTO customer_contacts (id, customer_id, name, phone, email, is_primary) VALUES (?, ?, ?, ?, ?, 1)",
            (contact_id, customer_id, contact, phone, email)
        )
    migrated = len(rows)

    # 为没有联系人的客户自动创建默认联系人
    cursor.execute("""
        SELECT c.id, c.name, c.phone, c.email FROM customers c
        WHERE NOT EXISTS (SELECT 1 FROM customer_contacts cc WHERE cc.customer_id = c.id)
    """)
    no_contact_rows = cursor.fetchall()
    auto_created = 0
    for row in no_contact_rows:
        customer_id, customer_name, phone, email = row
        contact_id = str(uuid.uuid4())
        cursor.execute(
            "INSERT INTO customer_contacts (id, customer_id, name, phone, email, is_primary) VALUES (?, ?, ?, ?, ?, 1)",
            (contact_id, customer_id, customer_name, phone or '', email or '')
        )
        auto_created += 1

    conn.commit()

    # 删除旧列（SQLite 需要重建表）
    cursor.execute("PRAGMA table_info(customers)")
    all_cols = cursor.fetchall()
    keep_cols = [(c[1], c[2], c[3], c[4]) for c in all_cols if c[1] not in ("contact", "phone", "email")]
    col_names = [c[0] for c in keep_cols]
    col_defs = ", ".join(
        f"{c[0]} {c[1]}" + (" NOT NULL" if c[2] else "") + (f" DEFAULT {c[3]}" if c[3] is not None else "")
        for c in keep_cols
    )

    cursor.execute("ALTER TABLE customers RENAME TO customers_old")
    cursor.execute(f"CREATE TABLE customers ({col_defs})")
    cursor.execute(f"INSERT INTO customers ({', '.join(col_names)}) SELECT {', '.join(col_names)} FROM customers_old")
    cursor.execute("DROP TABLE customers_old")
    conn.commit()
    conn.close()

    print(f"[MIGRATE] Migrated {migrated} contacts, auto-created {auto_created} defaults")


def _get_sqlite_type(col_type):
    """将 SQLAlchemy 类型转换为 SQLite 类型"""
    type_name = str(col_type)
    if 'VARCHAR' in type_name or 'STRING' in type_name:
        size = type_name.split('(')[-1].split(')')[0] if '(' in type_name else '255'
        return f'VARCHAR({size})'
    elif 'INTEGER' in type_name:
        return 'INTEGER'
    elif 'DECIMAL' in type_name or 'FLOAT' in type_name or 'NUMERIC' in type_name:
        return 'DECIMAL(15, 2)'
    elif 'DATE' in type_name:
        return 'DATE'
    elif 'DATETIME' in type_name or 'TIMESTAMP' in type_name:
        return 'DATETIME'
    elif 'TEXT' in type_name:
        return 'TEXT'
    elif 'BOOLEAN' in type_name or 'BOOL' in type_name:
        return 'BOOLEAN'
    elif 'ENUM' in type_name:
        return 'VARCHAR(20)'
    else:
        return 'VARCHAR(255)'
