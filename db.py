import os
import json
import sqlite3
import hashlib
import secrets
from datetime import datetime

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

def find_config_file(filename):
    for candidate in [
        os.path.join(BASE_DIR, "config", filename),
        os.path.join(BASE_DIR, filename)
    ]:
        if os.path.exists(candidate):
            return candidate
    return os.path.join(BASE_DIR, "config", filename)

CONFIG_PATH = find_config_file("config.json")
ENV_PATH = find_config_file(".env")

try:
    import pymysql
    import pymysql.cursors
    HAVE_PYMYSQL = True
except ImportError:
    HAVE_PYMYSQL = False

def load_config():
    if os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}

def load_env_overrides():
    env = {}
    if os.path.exists(ENV_PATH):
        with open(ENV_PATH, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    env[k.strip()] = v.strip().strip("'\"")
    return env

config = load_config()
db_cfg = config.get("database", {})
env_vars = load_env_overrides()

DB_ENGINE = env_vars.get("DB_ENGINE", db_cfg.get("engine", "sqlite")).lower()
MYSQL_HOST = env_vars.get("MYSQL_HOST", db_cfg.get("host", "127.0.0.1"))
MYSQL_PORT = int(env_vars.get("MYSQL_PORT", db_cfg.get("port", 3306)))
MYSQL_USER = env_vars.get("MYSQL_USER", db_cfg.get("user", "root"))
MYSQL_PASS = env_vars.get("MYSQL_PASSWORD", db_cfg.get("password", ""))
MYSQL_DB = env_vars.get("MYSQL_DATABASE", db_cfg.get("database", "tathastu"))
SQLITE_FILE = find_config_file(db_cfg.get("sqlite_fallback_path", "tathastu.db"))

class DatabaseConnection:
    def __init__(self):
        self.conn = None
        self.engine = None
        self._connect()

    def _connect(self):
        # Attempt MySQL if driver is installed and engine set to mysql
        if DB_ENGINE == "mysql" and HAVE_PYMYSQL:
            try:
                self.conn = pymysql.connect(
                    host=MYSQL_HOST,
                    port=MYSQL_PORT,
                    user=MYSQL_USER,
                    password=MYSQL_PASS,
                    database=MYSQL_DB,
                    charset="utf8mb4",
                    cursorclass=pymysql.cursors.DictCursor,
                    autocommit=True,
                    connect_timeout=3
                )
                self.engine = "mysql"
                return
            except Exception as err:
                print(f"[DB] MySQL connection to {MYSQL_HOST}:{MYSQL_PORT} failed ({err}). Using SQLite fallback.")

        # SQLite fallback
        self.conn = sqlite3.connect(SQLITE_FILE)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode = WAL;")
        self.conn.execute("PRAGMA synchronous = NORMAL;")
        self.engine = "sqlite"

    def cursor(self):
        return self.conn.cursor()

    def commit(self):
        if self.engine == "sqlite":
            self.conn.commit()

    def close(self):
        if self.conn:
            self.conn.close()

def get_db():
    return DatabaseConnection()

def init_db():
    db = get_db()
    cur = db.cursor()

    if db.engine == "mysql":
        cur.execute("""
        CREATE TABLE IF NOT EXISTS venues (
          id VARCHAR(32) NOT NULL,
          name VARCHAR(255) NOT NULL,
          short_name VARCHAR(100) NOT NULL,
          location VARCHAR(255) DEFAULT NULL,
          rooms VARCHAR(100) DEFAULT NULL,
          room_capacity INT UNSIGNED DEFAULT 30,
          speciality VARCHAR(255) DEFAULT NULL,
          description TEXT DEFAULT NULL,
          badge_class VARCHAR(100) DEFAULT NULL,
          created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
          updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
          PRIMARY KEY (id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
        """)

        cur.execute("""
        CREATE TABLE IF NOT EXISTS leads (
          id VARCHAR(64) NOT NULL,
          company_name VARCHAR(255) NOT NULL,
          event_title VARCHAR(255) NOT NULL,
          event_year INT UNSIGNED DEFAULT 2026,
          confirmed_delegates VARCHAR(100) DEFAULT 'Unstated',
          delegate_count INT UNSIGNED DEFAULT NULL,
          delegates_verification_status VARCHAR(255) DEFAULT NULL,
          event_dates_or_month VARCHAR(100) DEFAULT NULL,
          event_location VARCHAR(100) DEFAULT 'Pan-India',
          corporate_domain VARCHAR(255) DEFAULT NULL,
          decision_maker_target_roles VARCHAR(255) DEFAULT 'VP Human Resources, Head of Administration, Procurement Lead',
          mail_server_deliverability VARCHAR(100) DEFAULT NULL,
          quality_score INT UNSIGNED DEFAULT 65,
          audit_status VARCHAR(50) DEFAULT 'FLAGGED FOR REVIEW',
          audit_proof_note TEXT DEFAULT NULL,
          source_citation_url TEXT NOT NULL,
          snippet_evidence TEXT DEFAULT NULL,
          category VARCHAR(50) DEFAULT 'other',
          deal_value VARCHAR(50) DEFAULT NULL,
          recommended_venue_id VARCHAR(32) DEFAULT NULL,
          contact_status VARCHAR(50) DEFAULT 'New',
          meeting_scheduled_at VARCHAR(50) DEFAULT NULL,
          contacted_at VARCHAR(50) DEFAULT NULL,
          notes TEXT DEFAULT NULL,
          is_deleted TINYINT(1) DEFAULT 0,
          deleted_at VARCHAR(50) DEFAULT NULL,
          deletion_reason TEXT DEFAULT NULL,
          discovered_at VARCHAR(50) DEFAULT NULL,
          created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
          updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
          PRIMARY KEY (id),
          UNIQUE KEY uq_source_citation_url (source_citation_url(255)),
          KEY idx_event_year (event_year),
          KEY idx_delegate_count (delegate_count),
          KEY idx_category (category),
          KEY idx_contact_status (contact_status),
          KEY idx_is_deleted (is_deleted),
          KEY idx_recommended_venue (recommended_venue_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
        """)
    else:
        # SQLite dialect
        cur.execute("""
        CREATE TABLE IF NOT EXISTS venues (
          id TEXT PRIMARY KEY,
          name TEXT NOT NULL,
          short_name TEXT NOT NULL,
          location TEXT,
          rooms TEXT,
          room_capacity INTEGER DEFAULT 30,
          speciality TEXT,
          description TEXT,
          badge_class TEXT,
          created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
          updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """)

        cur.execute("""
        CREATE TABLE IF NOT EXISTS leads (
          id TEXT PRIMARY KEY,
          company_name TEXT NOT NULL,
          event_title TEXT NOT NULL,
          event_year INTEGER DEFAULT 2026,
          confirmed_delegates TEXT DEFAULT 'Unstated',
          delegate_count INTEGER,
          delegates_verification_status TEXT,
          event_dates_or_month TEXT,
          event_location TEXT DEFAULT 'Pan-India',
          corporate_domain TEXT,
          decision_maker_target_roles TEXT DEFAULT 'VP Human Resources, Head of Administration, Procurement Lead',
          mail_server_deliverability TEXT,
          quality_score INTEGER DEFAULT 65,
          audit_status TEXT DEFAULT 'FLAGGED FOR REVIEW',
          audit_proof_note TEXT,
          source_citation_url TEXT NOT NULL UNIQUE,
          snippet_evidence TEXT,
          category TEXT DEFAULT 'other',
          deal_value TEXT,
          recommended_venue_id TEXT,
          contact_status TEXT DEFAULT 'New',
          meeting_scheduled_at TEXT,
          contacted_at TEXT,
          notes TEXT,
          is_deleted INTEGER DEFAULT 0,
          deleted_at TEXT,
          deletion_reason TEXT,
          discovered_at TEXT,
          created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
          updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
          FOREIGN KEY (recommended_venue_id) REFERENCES venues(id)
        );
        """)
        # Migrate existing SQLite columns if missing
        try:
            cur.execute("ALTER TABLE leads ADD COLUMN contact_status TEXT DEFAULT 'New';")
        except Exception:
            pass
        try:
            cur.execute("ALTER TABLE leads ADD COLUMN notes TEXT;")
        except Exception:
            pass
        try:
            cur.execute("ALTER TABLE leads ADD COLUMN meeting_scheduled_at TEXT;")
        except Exception:
            pass
        try:
            cur.execute("ALTER TABLE leads ADD COLUMN contacted_at TEXT;")
        except Exception:
            pass
        try:
            cur.execute("ALTER TABLE leads ADD COLUMN is_deleted INTEGER DEFAULT 0;")
        except Exception:
            pass
        try:
            cur.execute("ALTER TABLE leads ADD COLUMN deleted_at TEXT;")
        except Exception:
            pass
        try:
            cur.execute("ALTER TABLE leads ADD COLUMN deletion_reason TEXT;")
        except Exception:
            pass

        cur.execute("CREATE INDEX IF NOT EXISTS idx_leads_url ON leads(source_citation_url);")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_leads_year ON leads(event_year);")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_leads_cat ON leads(category);")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_leads_contact ON leads(contact_status);")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_leads_deleted ON leads(is_deleted);")

    db.commit()
    db.close()

def get_seen_urls():
    db = get_db()
    cur = db.cursor()
    cur.execute("SELECT source_citation_url FROM leads;")
    rows = cur.fetchall()
    seen = set()
    for r in rows:
        val = r["source_citation_url"] if isinstance(r, dict) else r[0]
        if val:
            seen.add(val.strip())
    db.close()
    return seen

def get_venues():
    db = get_db()
    cur = db.cursor()
    cur.execute("SELECT id, name, short_name, location, rooms, room_capacity, speciality, description, badge_class FROM venues ORDER BY id ASC;")
    rows = cur.fetchall()
    venues = []
    for r in rows:
        d = dict(r)
        venues.append(d)
    db.close()
    return venues

def save_venue(v):
    db = get_db()
    cur = db.cursor()
    v_id = v.get("id")
    name = v.get("name", "Venue")
    short_name = v.get("short_name", name[:20])
    location = v.get("location", "")
    rooms = v.get("rooms", "")
    cap = int(v.get("room_capacity", 30))
    spec = v.get("speciality", "")
    desc = v.get("description", "")
    badge = v.get("badge_class", f"badge-venue-{v_id}")

    if db.engine == "mysql":
        sql = """
        INSERT INTO venues (id, name, short_name, location, rooms, room_capacity, speciality, description, badge_class)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE
          name=VALUES(name), short_name=VALUES(short_name), location=VALUES(location),
          rooms=VALUES(rooms), room_capacity=VALUES(room_capacity), speciality=VALUES(speciality),
          description=VALUES(description), badge_class=VALUES(badge_class);
        """
        cur.execute(sql, (v_id, name, short_name, location, rooms, cap, spec, desc, badge))
    else:
        sql = """
        INSERT INTO venues (id, name, short_name, location, rooms, room_capacity, speciality, description, badge_class)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          name=excluded.name, short_name=excluded.short_name, location=excluded.location,
          rooms=excluded.rooms, room_capacity=excluded.room_capacity, speciality=excluded.speciality,
          description=excluded.description, badge_class=excluded.badge_class;
        """
        cur.execute(sql, (v_id, name, short_name, location, rooms, cap, spec, desc, badge))

    db.commit()
    db.close()

def delete_venue(venue_id):
    db = get_db()
    cur = db.cursor()
    param = "%s" if db.engine == "mysql" else "?"
    cur.execute(f"DELETE FROM venues WHERE id = {param};", (venue_id,))
    db.commit()
    db.close()

def get_leads_count(active_only: bool = True):
    db = get_db()
    cur = db.cursor()
    sql = "SELECT COUNT(*) as count FROM leads WHERE is_deleted = 0;" if active_only else "SELECT COUNT(*) as count FROM leads;"
    cur.execute(sql)
    res = cur.fetchone()
    count = res["count"] if isinstance(res, dict) else res[0]
    db.close()
    return count

def get_leads(limit=1000, offset=0):
    db = get_db()
    cur = db.cursor()
    sql = """
    SELECT l.*, v.short_name as venue_short, v.name as venue_full, v.description as venue_desc, v.badge_class as venue_badge_cls
    FROM leads l
    LEFT JOIN venues v ON l.recommended_venue_id = v.id
    ORDER BY l.created_at DESC
    LIMIT %s OFFSET %s;
    """ if db.engine == "mysql" else """
    SELECT l.*, v.short_name as venue_short, v.name as venue_full, v.description as venue_desc, v.badge_class as venue_badge_cls
    FROM leads l
    LEFT JOIN venues v ON l.recommended_venue_id = v.id
    ORDER BY l.created_at DESC
    LIMIT ? OFFSET ?;
    """
    cur.execute(sql, (limit, offset))
    rows = cur.fetchall()
    leads = [dict(r) for r in rows]
    db.close()
    return leads

def get_max_lead_number():
    db = get_db()
    cur = db.cursor()
    cur.execute("SELECT id FROM leads;")
    rows = cur.fetchall()
    max_num = 0
    import re
    for r in rows:
        val = r["id"] if isinstance(r, dict) else r[0]
        nums = re.findall(r"\d+", val or "")
        if nums:
            n = int(nums[-1])
            if n > max_num:
                max_num = n
    db.close()
    return max_num

def insert_lead(lead):
    db = get_db()
    cur = db.cursor()

    # Ensure clean defaults
    clean_lead = dict(lead)
    if clean_lead.get("is_deleted") is None:
        clean_lead["is_deleted"] = 0
    if not clean_lead.get("contact_status"):
        clean_lead["contact_status"] = "New"

    fields = [
        "id", "company_name", "event_title", "event_year", "confirmed_delegates",
        "delegate_count", "delegates_verification_status", "event_dates_or_month",
        "event_location", "corporate_domain", "decision_maker_target_roles",
        "mail_server_deliverability", "quality_score", "audit_status",
        "audit_proof_note", "source_citation_url", "snippet_evidence",
        "category", "deal_value", "recommended_venue_id", "contact_status",
        "meeting_scheduled_at", "contacted_at", "notes", "is_deleted",
        "deleted_at", "deletion_reason", "discovered_at"
    ]

    values = [clean_lead.get(f) for f in fields]

    if db.engine == "mysql":
        placeholders = ", ".join(["%s"] * len(fields))
        sql = f"""
        INSERT INTO leads ({", ".join(fields)})
        VALUES ({placeholders})
        ON DUPLICATE KEY UPDATE
          company_name=VALUES(company_name),
          event_title=VALUES(event_title),
          event_year=VALUES(event_year),
          confirmed_delegates=VALUES(confirmed_delegates),
          delegate_count=VALUES(delegate_count),
          delegates_verification_status=VALUES(delegates_verification_status),
          event_dates_or_month=VALUES(event_dates_or_month),
          event_location=VALUES(event_location),
          corporate_domain=VALUES(corporate_domain),
          mail_server_deliverability=VALUES(mail_server_deliverability),
          quality_score=VALUES(quality_score),
          audit_status=VALUES(audit_status),
          audit_proof_note=VALUES(audit_proof_note),
          source_citation_url=VALUES(source_citation_url),
          snippet_evidence=VALUES(snippet_evidence),
          category=VALUES(category),
          deal_value=VALUES(deal_value),
          recommended_venue_id=VALUES(recommended_venue_id),
          is_deleted=VALUES(is_deleted);
        """
    else:
        placeholders = ", ".join(["?"] * len(fields))
        sql = f"""
        INSERT INTO leads ({", ".join(fields)})
        VALUES ({placeholders})
        ON CONFLICT(id) DO UPDATE SET
          company_name=excluded.company_name,
          event_title=excluded.event_title,
          event_year=excluded.event_year,
          confirmed_delegates=excluded.confirmed_delegates,
          delegate_count=excluded.delegate_count,
          delegates_verification_status=excluded.delegates_verification_status,
          event_dates_or_month=excluded.event_dates_or_month,
          event_location=excluded.event_location,
          corporate_domain=excluded.corporate_domain,
          mail_server_deliverability=excluded.mail_server_deliverability,
          quality_score=excluded.quality_score,
          audit_status=excluded.audit_status,
          audit_proof_note=excluded.audit_proof_note,
          source_citation_url=excluded.source_citation_url,
          snippet_evidence=excluded.snippet_evidence,
          category=excluded.category,
          deal_value=excluded.deal_value,
          recommended_venue_id=excluded.recommended_venue_id,
          is_deleted=excluded.is_deleted;
        """

    try:
        cur.execute(sql, values)
        db.commit()
    except Exception as err:
        print(f"[DB] Insert lead error: {err}")
    finally:
        db.close()

def update_lead_status(lead_id: str, status: str, notes: str = None, meeting_scheduled_at: str = None, contacted_at: str = None):
    db = get_db()
    cur = db.cursor()
    param = "%s" if db.engine == "mysql" else "?"
    updates = [f"contact_status = {param}"]
    vals = [status]
    if notes is not None:
        updates.append(f"notes = {param}")
        vals.append(notes)
    if meeting_scheduled_at is not None:
        updates.append(f"meeting_scheduled_at = {param}")
        vals.append(meeting_scheduled_at)
    if contacted_at is not None:
        updates.append(f"contacted_at = {param}")
        vals.append(contacted_at)
    vals.append(lead_id)
    sql = f"UPDATE leads SET {', '.join(updates)} WHERE id = {param};"
    cur.execute(sql, vals)
    db.commit()
    db.close()

def soft_delete_lead(lead_id: str, reason: str = None):
    db = get_db()
    cur = db.cursor()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    param = "%s" if db.engine == "mysql" else "?"
    sql = f"UPDATE leads SET is_deleted = 1, deleted_at = {param}, deletion_reason = {param} WHERE id = {param};"
    cur.execute(sql, (now_str, reason or "Removed from dashboard", lead_id))
    db.commit()
    db.close()

def restore_lead(lead_id: str):
    db = get_db()
    cur = db.cursor()
    param = "%s" if db.engine == "mysql" else "?"
    sql = f"UPDATE leads SET is_deleted = 0, deleted_at = NULL, deletion_reason = NULL WHERE id = {param};"
    cur.execute(sql, (lead_id,))
    db.commit()
    db.close()

def hash_password(password: str, salt: str) -> str:
    return hashlib.sha256((salt + password).encode('utf-8')).hexdigest()

def get_user(username: str):
    db = get_db()
    cur = db.cursor()
    param = "%s" if db.engine == "mysql" else "?"
    sql = f"SELECT id, username, password_hash, salt, role, max_unlocked_leads FROM users WHERE username = {param};"
    cur.execute(sql, (username,))
    row = cur.fetchone()
    db.close()
    if row:
        return dict(row)
    return None

def verify_user(username: str, password: str):
    user = get_user(username)
    if not user:
        return None
    salt = user.get("salt", "")
    expected_hash = user.get("password_hash", "")
    calculated_hash = hash_password(password, salt)
    if calculated_hash == expected_hash:
        return {
            "id": user.get("id"),
            "username": user.get("username"),
            "role": user.get("role", "client"),
            "max_unlocked_leads": user.get("max_unlocked_leads", 50)
        }
    return None

def create_or_update_user(username: str, password: str, role: str = "client", max_leads: int = 50):
    db = get_db()
    cur = db.cursor()
    salt = secrets.token_hex(16)
    pwd_hash = hash_password(password, salt)
    if db.engine == "mysql":
        sql = """
        INSERT INTO users (username, password_hash, salt, role, max_unlocked_leads)
        VALUES (%s, %s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE
            password_hash=VALUES(password_hash),
            salt=VALUES(salt),
            role=VALUES(role),
            max_unlocked_leads=VALUES(max_unlocked_leads);
        """
        cur.execute(sql, (username, pwd_hash, salt, role, max_leads))
    else:
        sql = """
        INSERT INTO users (username, password_hash, salt, role, max_unlocked_leads)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(username) DO UPDATE SET
            password_hash=excluded.password_hash,
            salt=excluded.salt,
            role=excluded.role,
            max_unlocked_leads=excluded.max_unlocked_leads;
        """
        cur.execute(sql, (username, pwd_hash, salt, role, max_leads))
    db.commit()
    db.close()
    return True

def delete_user(username: str) -> bool:
    db = get_db()
    cur = db.cursor()
    param = "%s" if db.engine == "mysql" else "?"
    cur.execute(f"DELETE FROM users WHERE username = {param};", (username,))
    db.commit()
    db.close()
    return True

# Auto-initialize database tables on first import
try:
    init_db()
except Exception as e:
    print(f"[DB] Init warning: {e}")
