# ================================================
# db/session.py
# 🔹 SQLite Session Manager - Pure SQLAlchemy
# ================================================

import os
import logging
from contextlib import contextmanager
from typing import Generator
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker, Session
from db.models import Base

logger = logging.getLogger(__name__)

# ================================================
# Database Configuration
# ================================================

# SQLite database path
# ✅ مهم: اجعل المسار ثابتاً بالنسبة للمشروع لتفادي إنشاء DB جديدة عند التشغيل من CWD مختلف.
_PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
_DEFAULT_DB_PATH = os.path.join(_PROJECT_ROOT, "db", "medical_reports.db")
DATABASE_PATH = os.getenv("DATABASE_PATH") or _DEFAULT_DB_PATH

# Create SQLite URL
DATABASE_URL = f"sqlite:///{DATABASE_PATH}"

# 🚀 Create engine with high-performance settings for heavy load
engine = create_engine(
    DATABASE_URL,
    echo=False,
    connect_args={
        "check_same_thread": False,
        "timeout": 30,
        "isolation_level": None
    },
    pool_pre_ping=True,
    pool_recycle=600,   # إعادة تدوير الاتصالات كل 10 دقائق
    pool_size=5,        # SQLite ملف واحد — pool صغير يقلل الـ contention
    max_overflow=10,
    pool_timeout=20,
)


@event.listens_for(engine, "connect")
def _set_sqlite_pragmas(dbapi_connection, connection_record):
    """
    Enforce SQLite PRAGMAs on every new connection to avoid drift.
    """
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA foreign_keys=OFF")
        cursor.execute("PRAGMA busy_timeout=3000")
        cursor.execute("PRAGMA cache_size=-32000")    # 32MB cache في الذاكرة
        cursor.execute("PRAGMA temp_store=MEMORY")    # العمليات المؤقتة في RAM
        cursor.execute("PRAGMA mmap_size=134217728")  # 128MB memory-mapped I/O
        cursor.execute("PRAGMA wal_autocheckpoint=100")
    finally:
        cursor.close()

# Create session factory
SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine
)


def _table_exists(conn, table_name: str) -> bool:
    row = conn.execute(
        text("SELECT 1 FROM sqlite_master WHERE type='table' AND name=:name"),
        {"name": table_name},
    ).fetchone()
    return row is not None


def _table_columns(conn, table_name: str) -> set[str]:
    if not _table_exists(conn, table_name):
        return set()
    return {
        row[1]
        for row in conn.execute(text(f"PRAGMA table_info({table_name})")).fetchall()
    }


def _add_column_if_missing(conn, table_name: str, columns: set[str], column_name: str, ddl: str) -> None:
    if column_name in columns:
        return
    conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {ddl}"))
    columns.add(column_name)
    logger.info(f"[db] added column {table_name}.{column_name}")


def _ensure_schema_compatibility(target_engine=None) -> None:
    """
    Idempotent SQLite compatibility migration for older production databases.

    Structured in two independent phases so that healthcare / general-services
    migrations always run, even when the optional `translators` table is absent.

    Phase 1 — column additions (always run, no early-exit):
        • users
        • wound_records
        • medication_records
        • gs_arrival_patients
        • gs_departure_records
        • gs_arrival_companions (residency fields)

    Phase 2 — translator link (optional, only when translators table exists):
        • link legacy translator rows to the users table.
    """
    target_engine = target_engine or engine
    try:
        logger.info("[db] schema compatibility check started")
        with target_engine.begin() as conn:

            # ── Phase 1a: users table ─────────────────────────────────────────
            if _table_exists(conn, "users"):
                usr_cols = _table_columns(conn, "users")
                for col, ddl in {
                    "tg_user_id":        "INTEGER",
                    "chat_id":           "INTEGER",
                    "first_name":        "VARCHAR(255)",
                    "last_name":         "VARCHAR(255)",
                    "full_name":         "VARCHAR(255)",
                    "username":          "VARCHAR(255)",
                    "phone_number":      "VARCHAR(50)",
                    "email":             "VARCHAR(255)",
                    "role":              "VARCHAR(50)",
                    "status":            "VARCHAR(50)",
                    "is_approved":       "INTEGER",
                    "is_admin":          "INTEGER",
                    "is_active":         "INTEGER",
                    "is_suspended":      "INTEGER",
                    "suspension_reason": "TEXT",
                    "suspended_at":      "DATETIME",
                    "registration_date": "DATETIME",
                    "last_active":       "DATETIME",
                    "total_reports":     "INTEGER",
                    "created_at":        "DATETIME",
                    "updated_at":        "DATETIME",
                }.items():
                    _add_column_if_missing(conn, "users", usr_cols, col, ddl)

                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_users_tg_user_id ON users (tg_user_id)"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_users_is_approved ON users (is_approved)"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_users_is_active ON users (is_active)"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_users_created_at ON users (created_at)"))

            # ── Phase 1b: healthcare — wound_records ──────────────────────────
            # Columns added when the woundcare workflow was redesigned (11-step).
            # Old tables only had: wound_types, wound_type_labels, image_file_ids,
            # image_count, notes, created_by, created_at, updated_at.
            if _table_exists(conn, "wound_records"):
                wnd_cols = _table_columns(conn, "wound_records")
                for col, ddl in {
                    "medical_departments_json": "TEXT",
                    "operation_name":           "TEXT",
                    "phase":                    "TEXT",
                    "phase_label":              "TEXT",
                    "condition_description":    "TEXT",
                    "supplies_json":            "TEXT",
                    "specialist_name":          "TEXT",
                }.items():
                    _add_column_if_missing(conn, "wound_records", wnd_cols, col, ddl)

            # ── Phase 1c: healthcare — medication_records ─────────────────────
            # Columns added when the medications workflow was redesigned (10-step).
            # Old tables only had: medication_ids, medication_labels, image_file_ids,
            # image_count, notes, specialist_name, created_by, created_at, updated_at.
            if _table_exists(conn, "medication_records"):
                med_cols = _table_columns(conn, "medication_records")
                for col, ddl in {
                    "medical_departments_json": "TEXT",
                    "item_count":               "INTEGER",
                    "dispense_source":          "VARCHAR(50)",
                }.items():
                    _add_column_if_missing(conn, "medication_records", med_cols, col, ddl)

            # ── Phase 1d: general services — arrivals / departures ────────────
            if _table_exists(conn, "gs_arrival_patients"):
                ap_cols = _table_columns(conn, "gs_arrival_patients")
                _add_column_if_missing(conn, "gs_arrival_patients", ap_cols, "arrival_status",      "VARCHAR(20)")
                _add_column_if_missing(conn, "gs_arrival_patients", ap_cols, "departure_record_id", "INTEGER")
                _add_column_if_missing(conn, "gs_arrival_patients", ap_cols, "residence_expiry",    "VARCHAR(50)")
                _add_column_if_missing(conn, "gs_arrival_patients", ap_cols, "residence_file_id",   "VARCHAR(255)")
                # ✅ حقول فردية إضافية — جولة توسيع تدفق الواصلين (اختيار إلزامي من السجل)
                _add_column_if_missing(conn, "gs_arrival_patients", ap_cols, "arrival_date",        "VARCHAR(50)")
                _add_column_if_missing(conn, "gs_arrival_patients", ap_cols, "passport_expiry",     "VARCHAR(50)")
                _add_column_if_missing(conn, "gs_arrival_patients", ap_cols, "entry_stamp_file_id", "VARCHAR(255)")
                _add_column_if_missing(conn, "gs_arrival_patients", ap_cols, "tickets_file_id",     "VARCHAR(255)")
                _add_column_if_missing(conn, "gs_arrival_patients", ap_cols, "services_provided",   "TEXT")
                _add_column_if_missing(conn, "gs_arrival_patients", ap_cols, "escort_entity",       "VARCHAR(255)")
                _add_column_if_missing(conn, "gs_arrival_patients", ap_cols, "residence_address",   "TEXT")
                # ✅ مدينة الإقامة — لتقارير الخدمات العامة (2026-12-11)
                _add_column_if_missing(conn, "gs_arrival_patients", ap_cols, "city",                "VARCHAR(100)")

            if _table_exists(conn, "patients"):
                pt_cols = _table_columns(conn, "patients")
                # ✅ خروج المريض (سفر/وفاة) — 2026-12-12
                for col, ddl in (("exit_type", "VARCHAR(20)"), ("exit_date", "VARCHAR(20)"),
                                 ("exit_note", "TEXT"), ("exit_by", "INTEGER"),
                                 ("exit_by_name", "VARCHAR(255)"), ("exit_companions", "TEXT"),
                                 ("exit_documented_at", "DATETIME")):
                    _add_column_if_missing(conn, "patients", pt_cols, col, ddl)

            if _table_exists(conn, "translator_day_status"):
                ds_cols = _table_columns(conn, "translator_day_status")
                # ✅ من سجّل الغياب: المترجم بنفسه (1) أو الإدارة (فارغ) — 2026-12-24
                _add_column_if_missing(conn, "translator_day_status", ds_cols, "by_self", "INTEGER")

            if _table_exists(conn, "translator_leave_requests"):
                lr_cols = _table_columns(conn, "translator_leave_requests")
                # ✅ مرفقات طلب الإجازة (JSON: [{"t": "photo|doc", "id": file_id}]) — 2026-12-13
                _add_column_if_missing(conn, "translator_leave_requests", lr_cols, "attachments", "TEXT")

            if _table_exists(conn, "treatment_plans"):
                tp_cols = _table_columns(conn, "treatment_plans")
                # ✅ نظام الدورة للكيماوي (دورة واحدة / عدة جلسات) — 2026-12-12
                _add_column_if_missing(conn, "treatment_plans", tp_cols, "cycle_has_sessions", "INTEGER")

            if _table_exists(conn, "gs_departure_records"):
                dr_cols = _table_columns(conn, "gs_departure_records")
                _add_column_if_missing(conn, "gs_departure_records", dr_cols, "arrival_patient_ids", "TEXT")
                # ✅ تاريخ المغادرة المختار فعلاً (كان لا يُحفَظ) — 2026-12-11
                _add_column_if_missing(conn, "gs_departure_records", dr_cols, "departure_date",      "DATETIME")

            if _table_exists(conn, "gs_arrival_companions"):
                ac_cols = _table_columns(conn, "gs_arrival_companions")
                _add_column_if_missing(conn, "gs_arrival_companions", ac_cols, "residence_expiry",  "VARCHAR(50)")
                _add_column_if_missing(conn, "gs_arrival_companions", ac_cols, "residence_file_id", "VARCHAR(255)")
                # ✅ نفس الحقول الإضافية للمريض — المرافق يمر بنفس القائمة الكاملة
                _add_column_if_missing(conn, "gs_arrival_companions", ac_cols, "arrival_date",        "VARCHAR(50)")
                _add_column_if_missing(conn, "gs_arrival_companions", ac_cols, "passport_expiry",     "VARCHAR(50)")
                _add_column_if_missing(conn, "gs_arrival_companions", ac_cols, "entry_stamp_file_id", "VARCHAR(255)")
                _add_column_if_missing(conn, "gs_arrival_companions", ac_cols, "tickets_file_id",     "VARCHAR(255)")
                _add_column_if_missing(conn, "gs_arrival_companions", ac_cols, "notes",               "TEXT")
                _add_column_if_missing(conn, "gs_arrival_companions", ac_cols, "services_provided",   "TEXT")
                _add_column_if_missing(conn, "gs_arrival_companions", ac_cols, "escort_entity",       "VARCHAR(255)")
                _add_column_if_missing(conn, "gs_arrival_companions", ac_cols, "residence_address",   "TEXT")

            # ── Phase 1f: hospitals — مدينة المستشفى (فصل قوائم تشناي) ────────
            if _table_exists(conn, "hospitals"):
                hosp_cols = _table_columns(conn, "hospitals")
                _add_column_if_missing(conn, "hospitals", hosp_cols, "city", "VARCHAR(50)")
                # وسم تلقائي لمرة واحدة: المستشفيات التي يحوي اسمها "chennai"
                # تُعلَّم مدينتها تشناي — حتى لا يحتاج الأدمن ضبطها يدوياً.
                conn.execute(text(
                    "UPDATE hospitals SET city = 'chennai' "
                    "WHERE (city IS NULL OR city = '') AND LOWER(name) LIKE '%chennai%'"
                ))

            # ── Phase 1e: pharmacy financial records — حذف ناعم للفاتورة ──────
            if _table_exists(conn, "pharmacy_financial_records"):
                pfr_cols = _table_columns(conn, "pharmacy_financial_records")
                _add_column_if_missing(conn, "pharmacy_financial_records", pfr_cols, "is_deleted", "BOOLEAN DEFAULT 0")
                _add_column_if_missing(conn, "pharmacy_financial_records", pfr_cols, "deleted_by", "INTEGER")
                _add_column_if_missing(conn, "pharmacy_financial_records", pfr_cols, "deleted_at", "DATETIME")

            # ── Phase 2: translator link (optional) ───────────────────────────
            # This block is entirely optional — it only runs when the legacy
            # `translators` directory table is present.  Nothing above depends on it.
            if not _table_exists(conn, "translators"):
                logger.info("[db] schema compatibility check completed (no translators table — skipping link phase)")
                return

            translator_columns = _table_columns(conn, "translators")
            if not {"translator_id", "name"}.issubset(translator_columns):
                logger.info("[db] schema compatibility check completed (translators table has unexpected schema)")
                return

            # First repair existing user rows by exact unique name when safe.
            conn.execute(text("""
                UPDATE users
                SET
                    tg_user_id = (
                        SELECT t.translator_id
                        FROM translators t
                        WHERE LOWER(TRIM(COALESCE(t.name, ''))) = LOWER(TRIM(COALESCE(users.full_name, '')))
                        LIMIT 1
                    ),
                    chat_id = COALESCE(chat_id, (
                        SELECT t.translator_id
                        FROM translators t
                        WHERE LOWER(TRIM(COALESCE(t.name, ''))) = LOWER(TRIM(COALESCE(users.full_name, '')))
                        LIMIT 1
                    )),
                    is_approved = COALESCE(is_approved, 1),
                    is_active = COALESCE(is_active, 1),
                    is_suspended = COALESCE(is_suspended, 0),
                    role = COALESCE(role, 'user'),
                    status = COALESCE(status, 'approved'),
                    created_at = COALESCE(created_at, CURRENT_TIMESTAMP),
                    updated_at = COALESCE(updated_at, CURRENT_TIMESTAMP),
                    registration_date = COALESCE(registration_date, CURRENT_TIMESTAMP),
                    last_active = COALESCE(last_active, CURRENT_TIMESTAMP),
                    total_reports = COALESCE(total_reports, 0)
                WHERE (tg_user_id IS NULL OR tg_user_id = 0)
                  AND full_name IS NOT NULL
                  AND TRIM(full_name) != ''
                  AND (
                      SELECT COUNT(*)
                      FROM translators t
                      WHERE LOWER(TRIM(COALESCE(t.name, ''))) = LOWER(TRIM(COALESCE(users.full_name, '')))
                  ) = 1
                  AND NOT EXISTS (
                      SELECT 1
                      FROM users existing
                      WHERE existing.tg_user_id = (
                          SELECT t.translator_id
                          FROM translators t
                          WHERE LOWER(TRIM(COALESCE(t.name, ''))) = LOWER(TRIM(COALESCE(users.full_name, '')))
                          LIMIT 1
                      )
                  )
                  AND (
                      SELECT t.translator_id
                      FROM translators t
                      WHERE LOWER(TRIM(COALESCE(t.name, ''))) = LOWER(TRIM(COALESCE(users.full_name, '')))
                      LIMIT 1
                  ) NOT IN (SELECT translator_id + 1 FROM translators)
            """))

            # Then create platform user rows for remaining directory translators.
            # ⚠️ إلا الأسماء بلا آيدي حقيقي: الاسم المضاف بلا آيدي يأخذ من SQLite
            # «أكبر رقم + 1» (translator_id مفتاح أساسي)، فكان يُنشأ له هنا حساب
            # معتمَد برقم وهمي ويظهر الشخص مرتين (سجل الصيانة 192). العلامة: الرقم
            # الذي يسبقه مباشرة موجود في الدليل — لا يحدث بين آيديات حقيقية.
            conn.execute(text("""
                INSERT INTO users (
                    tg_user_id, chat_id, full_name, role, status,
                    is_approved, is_admin, is_active, is_suspended,
                    registration_date, last_active, total_reports,
                    created_at, updated_at
                )
                SELECT
                    t.translator_id, t.translator_id, t.name,
                    'user', 'approved', 1, 0, 1, 0,
                    CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, 0,
                    CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
                FROM translators t
                WHERE t.translator_id IS NOT NULL
                  AND t.translator_id > 0
                  AND NOT EXISTS (
                      SELECT 1 FROM users u WHERE u.tg_user_id = t.translator_id
                  )
                  AND t.translator_id NOT IN (SELECT translator_id + 1 FROM translators)
            """))

        logger.info("[db] schema compatibility check completed")

    except Exception as exc:
        logger.warning(f"⚠️ Schema compatibility migration skipped: {exc}", exc_info=True)


# ================================================
# Database Initialization
# ================================================

def init_database():
    """
    Initialize database - create all tables
    This is safe to call multiple times
    """
    try:
        logger.info("🔧 Initializing SQLite database...")
        
        # Create all tables first
        Base.metadata.create_all(bind=engine)
        _ensure_schema_compatibility()
        logger.info(f"✅ Database tables created: {DATABASE_PATH}")

        try:
            from services.translators_service import seed_translators_directory, sync_reports_translator_ids
            seeded = seed_translators_directory()
            synced = sync_reports_translator_ids()
            _ensure_schema_compatibility()
            if seeded or synced:
                logger.info(f"✅ Translators seeded/updated: {seeded}, Reports synced: {synced}")
        except Exception as seed_error:
            logger.warning(f"⚠️ Seed/sync translators skipped: {seed_error}")
        
        # Enable WAL mode for better concurrency
        try:
            with engine.connect() as conn:
                conn.execute(text("PRAGMA journal_mode=WAL"))
                conn.execute(text("PRAGMA synchronous=NORMAL"))
                conn.execute(text("PRAGMA cache_size=-64000"))  # 64MB cache
                conn.execute(text("PRAGMA temp_store=MEMORY"))
                conn.execute(text("PRAGMA foreign_keys=OFF"))  # Disabled: Report model uses denormalized fields
                conn.execute(text("PRAGMA busy_timeout=5000")) # 5s busy timeout
                conn.commit()
            logger.info(f"✅ WAL mode enabled for optimal concurrency")
            
            # Run startup health check
            from db.maintenance import DatabaseMaintenance
            DatabaseMaintenance.check_db_health_startup()
            
        except Exception as pragma_error:
            logger.warning(f"⚠️ Could not set PRAGMA settings: {pragma_error}")
            # Continue anyway - database will work without optimizations
        
        return True
    except Exception as e:
        logger.error(f"❌ Database initialization failed: {e}")
        import traceback
        traceback.print_exc()
        return False


def drop_all_tables():
    """
    Drop all tables - USE WITH CAUTION!
    Only for testing/development
    """
    logger.warning("⚠️ Dropping all tables...")
    Base.metadata.drop_all(bind=engine)
    logger.info("✅ All tables dropped")


# ================================================
# Session Management
# ================================================

@contextmanager
def get_db() -> Generator[Session, None, None]:
    """
    Get database session with automatic cleanup
    
    Usage:
        with get_db() as db:
            user = db.query(User).first()
    """
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception as e:
        session.rollback()
        logger.error(f"❌ Database error: {e}")
        raise
    finally:
        session.close()


def get_session() -> Session:
    """
    Get a new database session
    
    Note: You must close this session manually!
    Prefer using get_db() context manager instead.
    """
    return SessionLocal()


# ================================================
# Database Health Check
# ================================================

def health_check() -> bool:
    """
    Check if database is accessible and healthy
    
    Returns:
        True if database is healthy, False otherwise
    """
    try:
        from sqlalchemy import text
        with get_db() as db:
            # Try a simple query
            db.execute(text("SELECT 1"))
        return True
    except Exception as e:
        logger.error(f"❌ Database health check failed: {e}")
        return False


def get_database_info() -> dict:
    """
    Get database information
    
    Returns:
        Dictionary with database stats
    """
    try:
        with get_db() as db:
            from db.models import User, Report, Patient
            
            info = {
                "path": DATABASE_PATH,
                "url": DATABASE_URL,
                "healthy": True,
                "users_count": db.query(User).count(),
                "reports_count": db.query(Report).count(),
                "patients_count": db.query(Patient).count()
            }
            return info
    except Exception as e:
        logger.error(f"❌ Error getting database info: {e}")
        return {
            "path": DATABASE_PATH,
            "url": DATABASE_URL,
            "healthy": False,
            "error": str(e)
        }


# ================================================
# Cleanup
# ================================================

def close_connection():
    """
    Close database connection pool
    Call this on application shutdown
    """
    try:
        engine.dispose()
        logger.info("✅ Database connection pool closed")
    except Exception as e:
        logger.error(f"❌ Error closing database: {e}")


# ================================================
# Auto-initialization
# ================================================

# ================================================
# Persistent Storage Integration
# ================================================

# Download database from Cloud Storage on startup (DISABLED FOR FRESH START)
# This will be re-enabled after first successful deployment
# try:
#     from db.persistent_storage import restore_database_on_startup
#     if restore_database_on_startup():
#         logger.info("DB restored from GCS")
# except Exception as e:
#     pass  # Continue silently
logger.info("Database restore DISABLED - starting fresh")

# Create database directory if it doesn't exist
try:
    import os
    import shutil
    os.makedirs(os.path.dirname(DATABASE_PATH), exist_ok=True)
    
    # Check if database exists and is not empty
    db_exists = os.path.exists(DATABASE_PATH) and os.path.getsize(DATABASE_PATH) > 0
    
    if not db_exists:
        # Try to load from initial database file (for first deployment)
        initial_db_path = os.path.join(os.path.dirname(DATABASE_PATH), "medical_reports_initial.db")
        
        if os.path.exists(initial_db_path) and os.path.getsize(initial_db_path) > 0:
            logger.info("📥 Loading database from initial file...")
            try:
                shutil.copy2(initial_db_path, DATABASE_PATH)
                db_size = os.path.getsize(DATABASE_PATH) / 1024
                logger.info(f"✅ Database loaded from initial file: {db_size:.2f} KB")
                Base.metadata.create_all(bind=engine)
                _ensure_schema_compatibility()
            except Exception as copy_error:
                logger.warning(f"⚠️ Failed to copy initial database: {copy_error}")
                logger.info("Creating new database tables...")
                Base.metadata.create_all(bind=engine)
                _ensure_schema_compatibility()
                logger.info("✅ Database tables created")
        else:
            logger.info("Creating new database tables...")
            Base.metadata.create_all(bind=engine)
            _ensure_schema_compatibility()
            logger.info("✅ Database tables created")
    else:
        db_size = os.path.getsize(DATABASE_PATH) / 1024
        logger.info(f"✅ Database loaded: {db_size:.2f} KB")
        # Ensure all tables exist (for migrations)
        Base.metadata.create_all(bind=engine)
        _ensure_schema_compatibility()
except Exception as e:
    logger.warning(f"Database init warning: {e}")
    import traceback
    traceback.print_exc()
