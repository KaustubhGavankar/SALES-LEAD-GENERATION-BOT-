import os
import sys
import time
import json
import csv
import re
import subprocess
import threading
import logging
import secrets
from urllib.parse import urlparse, parse_qs
from http.server import HTTPServer, SimpleHTTPRequestHandler
import socketserver
from typing import Dict, Any, List, Optional, Tuple, Set

import db

# Active in-memory user sessions: token -> { id, username, role, max_unlocked_leads, login_time }
SESSIONS: Dict[str, Dict[str, Any]] = {}

def extract_auth_token(handler) -> Optional[str]:
    # 1. Authorization header: Bearer <token>
    auth_hdr = handler.headers.get("Authorization", "")
    if auth_hdr.startswith("Bearer "):
        return auth_hdr[7:].strip()
    
    # 2. Query param: ?token=<token>
    parsed = urlparse(handler.path)
    qs = parse_qs(parsed.query)
    if "token" in qs and qs["token"]:
        return qs["token"][0].strip()

    # 3. Cookie: tathastu_token=<token>
    cookie_hdr = handler.headers.get("Cookie", "")
    for part in cookie_hdr.split(";"):
        part = part.strip()
        if part.startswith("tathastu_token="):
            return part.split("=", 1)[1].strip()

    return None

def get_session(handler) -> Optional[Dict[str, Any]]:
    token = extract_auth_token(handler)
    if token and token in SESSIONS:
        return SESSIONS[token]
    return None

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S"
)
logger = logging.getLogger("server")

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

def resolve_path(filename: str) -> str:
    for candidate in [
        os.path.join(BASE_DIR, "config", filename),
        os.path.join(BASE_DIR, filename)
    ]:
        if os.path.exists(candidate):
            return candidate
    return os.path.join(BASE_DIR, "config", filename)

def load_server_config() -> Dict[str, Any]:
    cfg_file = resolve_path("config.json")
    if os.path.exists(cfg_file):
        with open(cfg_file, "r", encoding="utf-8") as f:
            return json.load(f)
    return {
        "server": {"host": "0.0.0.0", "port": 10000},
        "storage": {
            "csv_filename": "TATHASTU_VERIFIED_LEADS_2025_2026.csv",
            "venues_filename": "venues.json"
        }
    }

config = load_server_config()
CSV_PATH = resolve_path(config.get("storage", {}).get("csv_filename", "TATHASTU_VERIFIED_LEADS_2025_2026.csv"))
VENUES_PATH = resolve_path(config.get("storage", {}).get("venues_filename", "venues.json"))

PORT = int(os.environ.get("PORT", config.get("server", {}).get("port", 10000)))
HOST = os.environ.get("HOST", config.get("server", {}).get("host", "0.0.0.0"))

class HarvesterSupervisor:
    def __init__(self):
        self.lock = threading.Lock()
        self.process: Optional[subprocess.Popen] = None
        self.is_running = False
        self.start_time: Optional[float] = None
        self.session_start_count = 0
        self.total_leads = 0
        self.session_leads = 0
        self.active_query = "Idle / Standby"
        self.recent_logs: List[str] = []
        self._sync_total()

    def _sync_total(self) -> int:
        try:
            cnt = db.get_leads_count()
            if cnt > 0:
                self.total_leads = cnt
                return cnt
        except Exception:
            pass

        if os.path.exists(CSV_PATH) and os.path.getsize(CSV_PATH) > 0:
            try:
                with open(CSV_PATH, "r", encoding="utf-8-sig") as f:
                    reader = csv.DictReader(f)
                    self.total_leads = sum(1 for _ in reader)
                    return self.total_leads
            except Exception:
                pass
        return 0

    def get_status(self) -> Dict[str, Any]:
        with self.lock:
            self._sync_total()
            if self.is_running:
                self.session_leads = max(0, self.total_leads - self.session_start_count)
            return {
                "is_running": self.is_running,
                "total_leads": self.total_leads,
                "session_leads": self.session_leads,
                "active_query": self.active_query,
                "recent_logs": list(self.recent_logs),
                "start_time": self.start_time
            }

    def start(self) -> Dict[str, Any]:
        with self.lock:
            if self.is_running and self.process and self.process.poll() is None:
                return {"status": "already_running", "message": "Harvester is already running."}

            pipeline_script = resolve_path("pipeline.py")
            if not os.path.exists(pipeline_script):
                pipeline_script = resolve_path("run_modular_pipeline.py")

            if not os.path.exists(pipeline_script):
                return {"status": "error", "message": "Pipeline script not found."}

            try:
                self.session_start_count = self._sync_total()
                self.session_leads = 0
                env = os.environ.copy()
                env["PYTHONUNBUFFERED"] = "1"
                env["PYTHONIOENCODING"] = "utf-8"

                self.process = subprocess.Popen(
                    [sys.executable, "-u", pipeline_script],
                    cwd=BASE_DIR,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                    encoding="utf-8",
                    errors="replace",
                    env=env
                )
                self.is_running = True
                self.start_time = time.time()
                self.active_query = "Initializing query stream..."
                self.recent_logs.append("[System] Harvester process launched.")

                thread = threading.Thread(target=self._reader_loop, daemon=True)
                thread.start()
                return {"status": "started", "message": "Harvester started successfully."}
            except Exception as err:
                logger.error("Failed to spawn harvester: %s", err)
                self.is_running = False
                self.process = None
                return {"status": "error", "message": str(err)}

    def stop(self) -> Dict[str, Any]:
        with self.lock:
            if not self.is_running and (not self.process or self.process.poll() is not None):
                self.is_running = False
                self.process = None
                return {"status": "already_stopped", "message": "Harvester is not running."}

            try:
                if self.process:
                    pid = self.process.pid
                    try:
                        if os.name == "nt":
                            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True)
                        else:
                            self.process.terminate()
                    except Exception:
                        pass
                self.is_running = False
                self.process = None
                self.active_query = "Idle / Standby"
                self.recent_logs.append("[System] Harvester stopped.")
                return {"status": "stopped", "message": "Harvester stopped successfully."}
            except Exception as err:
                self.is_running = False
                self.process = None
                return {"status": "error", "message": str(err)}

    def _reader_loop(self):
        try:
            for raw_line in iter(self.process.stdout.readline, ""):
                line = raw_line.strip()
                if not line:
                    continue

                with self.lock:
                    self.recent_logs.append(line)
                    if len(self.recent_logs) > 60:
                        self.recent_logs.pop(0)

                    q_match = re.search(r'\[QUERY\s+[^:]+:\s*"([^"]+)"', line)
                    if q_match:
                        self.active_query = q_match.group(1)

                    if "[SAVED #" in line:
                        self._sync_total()
                        self.session_leads = max(0, self.total_leads - self.session_start_count)

            self.process.wait()
        except Exception as err:
            logger.error("Error reading harvester stdout: %s", err)
        finally:
            with self.lock:
                self.is_running = False
                self._sync_total()
                self.session_leads = max(0, self.total_leads - self.session_start_count)
                self.active_query = "Idle / Standby"
                self.process = None

supervisor = HarvesterSupervisor()

def get_venues_data() -> List[Dict[str, Any]]:
    try:
        venues = db.get_venues()
        if venues:
            return venues
    except Exception:
        pass

    if os.path.exists(VENUES_PATH):
        try:
            with open(VENUES_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return []

def classify_lead_for_ui(company: str, event: str) -> Tuple[str, str, str]:
    text = f"{company} {event}".lower()
    text_norm = re.sub(r"['’\`]", "", text)
    categories = config.get("categories", [])
    for cat in categories:
        for kw in cat.get("keywords", []):
            kw_clean = re.sub(r"['’\`]", "", kw.lower())
            pattern = r"\b" + re.escape(kw_clean) + r"\b"
            if re.search(pattern, text_norm):
                return cat["key"], cat["name"], cat.get("badge_class", "badge-cat-other")
    return "other", "All-Hands & Corporate Offsites", "badge-cat-other"

def parse_deal(d_str):
    nums = re.findall(r"\d+", str(d_str or ""))
    return int(nums[-1]) if nums else 0

def compute_unlocked_lead_ids(raw_leads: List[Dict[str, Any]], max_unlocked: int = 50) -> Set[Any]:
    """
    Selects exactly `max_unlocked` leads for the client:
      1. Top 10 overall leads (VIP, highest deal value, highest quality score) - matches VIP Showcase.
      2. Top remaining leads distributed evenly across mixed categories (e.g. 40 leads).
    """
    enriched = []
    for l in raw_leads:
        if l.get("is_deleted"):
            continue
        lid = l.get("id")
        del_cnt = l.get("delegate_count") or 0
        score = l.get("quality_score") or 70
        cat_key, cat_name, _ = classify_lead_for_ui(l.get("company_name", ""), l.get("event_title", ""))
        deal_num = parse_deal(l.get("deal_value"))
        is_vip = (deal_num >= 15 or (del_cnt and 25 <= del_cnt <= 60) or score >= 85)
        enriched.append({
            "id": lid,
            "is_vip": is_vip,
            "score": score,
            "del_cnt": del_cnt,
            "deal_num": deal_num,
            "cat_key": cat_key
        })

    # Sort overall: VIP first, deal value next, score next
    sorted_overall = sorted(
        enriched,
        key=lambda x: (1 if x["is_vip"] else 0, x["deal_num"], x["score"]),
        reverse=True
    )

    # 1. Top 10 overall leads
    top_10 = sorted_overall[:10]
    top_10_ids = set(x["id"] for x in top_10)

    # 2. Top remaining leads across mixed categories
    needed_mixed = max(0, max_unlocked - len(top_10_ids))
    rem_leads = [x for x in sorted_overall if x["id"] not in top_10_ids]
    by_cat: Dict[str, List[Any]] = {}
    for x in rem_leads:
        by_cat.setdefault(x["cat_key"], []).append(x)

    mixed_picked = []
    round_idx = 0
    while len(mixed_picked) < needed_mixed:
        picked_in_round = False
        for cat_k in sorted(by_cat.keys()):
            if round_idx < len(by_cat[cat_k]):
                mixed_picked.append(by_cat[cat_k][round_idx])
                picked_in_round = True
                if len(mixed_picked) >= needed_mixed:
                    break
        if not picked_in_round:
            break
        round_idx += 1

    return top_10_ids.union(set(x["id"] for x in mixed_picked))

class TathastuApiHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=BASE_DIR, **kwargs)

    def log_message(self, format, *args):
        # Suppress high-frequency status polling to keep console clean
        if len(args) > 0 and "/api/harvester/status" in str(args[0]):
            return
        super().log_message(format, *args)

    def send_json(self, data: Any, status_code: int = 200):
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(json.dumps(data, ensure_ascii=False).encode("utf-8"))

    def read_json_body(self) -> Dict[str, Any]:
        content_len = int(self.headers.get("Content-Length", 0))
        if content_len == 0:
            return {}
        raw = self.rfile.read(content_len).decode("utf-8")
        return json.loads(raw)

    def do_GET(self):
        # 0. API: Auth check
        if self.path.startswith("/api/auth/me"):
            session = get_session(self)
            if not session:
                self.send_json({"status": "unauthorized", "message": "Not authenticated"}, status_code=401)
                return
            self.send_json({"status": "success", "user": session})
            return

        # 1. API: Harvester status
        if self.path == "/api/harvester/status":
            self.send_json(supervisor.get_status())
            return

        # 2. API: Venues listing
        if self.path == "/api/venues":
            self.send_json(get_venues_data())
            return

        # 3. API: Leads listing (Protected & Role-based)
        if self.path.startswith("/api/leads"):
            session = get_session(self)
            if not session:
                self.send_json({"status": "unauthorized", "message": "Authentication required. Please sign in."}, status_code=401)
                return

            user_role = session.get("role", "client")
            max_unlocked = int(session.get("max_unlocked_leads", 50))

            leads_list = []
            try:
                db_leads = db.get_leads(limit=1000)
                if db_leads is not None:
                    unlocked_set: Optional[Set[Any]] = None
                    if user_role == "client" and db_leads:
                        unlocked_set = compute_unlocked_lead_ids(db_leads, max_unlocked=max_unlocked)

                    for idx, l in enumerate(db_leads):
                        score_val = l.get("quality_score") or 70
                        del_num = l.get("delegate_count") or 0
                        deal_val_str = l.get("deal_value") or "INR 12L - 20L"
                        deal_num = parse_deal(deal_val_str)
                        is_vip = (deal_num >= 15 or (del_num and 25 <= del_num <= 60) or score_val >= 85)
                        cat_key, cat_name, cat_badge = classify_lead_for_ui(l.get("company_name", ""), l.get("event_title", ""))
                        db_cat = l.get("category")
                        categories_list = config.get("categories", [])
                        cat_dict = {c["key"]: c for c in categories_list}
                        if db_cat and db_cat in cat_dict:
                            cat_key = db_cat
                            cat_name = cat_dict[db_cat]["name"]
                            cat_badge = cat_dict[db_cat].get("badge_class", "badge-cat-other")

                        lead_id = l.get("id")
                        is_locked = (user_role == "client" and (unlocked_set is not None and lead_id not in unlocked_set))
                        real_url = l.get("source_citation_url") or "#"
                        real_domain = l.get("corporate_domain") or ""
                        real_snippet = l.get("snippet_evidence") or ""
                        real_proof = l.get("audit_proof_note") or ""

                        if del_num and del_num > 0:
                            min_r = max(10, int(del_num * 0.6))
                            max_r = max(min_r + 5, int(del_num * 0.75))
                            rooms_str = f"{min_r}–{max_r} Luxury Rooms/Villas"
                        else:
                            rooms_str = "20–35 Luxury Villas"

                        leads_list.append({
                            "id": l.get("id"),
                            "company": l.get("company_name"),
                            "event": l.get("event_title"),
                            "year": str(l.get("event_year") or "2026"),
                            "delegates": l.get("confirmed_delegates") or "Corporate Group",
                            "del_num": del_num,
                            "rooms": rooms_str,
                            "deal_val": deal_val_str,
                            "dates": l.get("event_dates_or_month") or "Annual",
                            "location": l.get("event_location") or "Pan-India",
                            "is_vip": is_vip,
                            "score": score_val,
                            "domain": "Verified Corporate Domain" if is_locked else real_domain,
                            "url": "#" if is_locked else real_url,
                            "snippet": "🔒 [PREMIUM LOCKED] Clickable citation source and full procurement target roles are unlocked upon subscription." if is_locked else real_snippet,
                            "discovered_at": l.get("discovered_at") or "",
                            "category": cat_key,
                            "cat_name": cat_name,
                            "cat_badge_cls": cat_badge,
                            "venue_id": l.get("recommended_venue_id") or "pench",
                            "venue_short": l.get("venue_short") or "Pench Buyout",
                            "venue_full": l.get("venue_full") or "Tathastu Pench Luxury Resort",
                            "venue_desc": l.get("venue_desc") or "",
                            "venue_badge_cls": l.get("venue_badge_cls") or "badge-venue-pench",
                            "contact_status": l.get("contact_status") or "New",
                            "meeting_scheduled_at": l.get("meeting_scheduled_at") or "",
                            "contacted_at": l.get("contacted_at") or "",
                            "notes": l.get("notes") or "",
                            "is_deleted": bool(l.get("is_deleted", 0)),
                            "deleted_at": l.get("deleted_at") or "",
                            "deletion_reason": l.get("deletion_reason") or "",
                            "audit_status": l.get("audit_status") or "VERIFIED",
                            "audit_proof_note": "🔒 Verification source citation locked in demo preview." if is_locked else real_proof,
                            "roles": l.get("decision_maker_target_roles") or "VP HR, Administration, Procurement",
                            "mail_deliverability": l.get("mail_server_deliverability") or "Pending Check",
                            "is_locked": is_locked
                        })
                    if user_role == "client":
                        leads_list.sort(key=lambda x: (1 if x.get("is_locked") else 0))
                    self.send_json(leads_list)
                    return
            except Exception as err:
                logger.warning("DB read failed (%s), falling back to CSV.", err)

            # CSV fallback
            if os.path.exists(CSV_PATH):
                try:
                    with open(CSV_PATH, "r", encoding="utf-8-sig") as f:
                        reader = csv.DictReader(f)
                        for idx, row in enumerate(reader):
                            company = row.get("Company_Name", "Enterprise Lead").strip()
                            event = row.get("Event_Title", "Corporate Event").strip()
                            raw_del = row.get("Confirmed_Delegates", "").strip()
                            del_match = re.search(r"\d+", raw_del)
                            del_num = int(del_match.group(0)) if del_match else 0
                            score_raw = row.get("Quality_Score", "70").split("/")[0]
                            try:
                                score_int = int(score_raw)
                            except ValueError:
                                score_int = 70

                            cat_key, cat_name, cat_badge = classify_lead_for_ui(company, event)
                            is_locked = (user_role == "client" and idx >= max_unlocked)
                            real_url = row.get("Source_Citation_URL", "#").strip()

                            leads_list.append({
                                "id": row.get("Lead_ID", f"TAT-{idx+1:03d}"),
                                "company": company,
                                "event": event,
                                "year": row.get("Event_Year", "2026").strip(),
                                "delegates": raw_del if raw_del and raw_del != "Unstated" else "Corporate Group",
                                "del_num": del_num,
                                "rooms": "40-60 Rooms" if del_num >= 100 else "25-40 Rooms",
                                "deal_val": "INR 12L - 20L",
                                "dates": row.get("Event_Dates_or_Month", "Annual").strip(),
                                "location": row.get("Event_Location", "Pan-India").strip(),
                                "is_vip": (del_num >= 100 or score_int >= 85),
                                "score": score_int,
                                "domain": "Verified Corporate Domain" if is_locked else row.get("Corporate_Domain", "").strip(),
                                "url": "#" if is_locked else real_url,
                                "snippet": "🔒 [PREMIUM LOCKED] Clickable citation source and full procurement target roles are unlocked upon subscription." if is_locked else row.get("Snippet_Evidence", "").strip(),
                                "discovered_at": row.get("Discovered_At", "").strip(),
                                "category": cat_key,
                                "cat_name": cat_name,
                                "cat_badge_cls": cat_badge,
                                "venue_id": "pench",
                                "venue_short": "Pench Buyout",
                                "venue_full": "Tathastu Pench Luxury Resort",
                                "venue_desc": "Recommended for group buyouts.",
                                "venue_badge_cls": "badge-venue-pench",
                                "contact_status": "New",
                                "notes": "",
                                "audit_status": row.get("Audit_Status", "VERIFIED"),
                                "audit_proof_note": "🔒 Verification source citation locked in demo preview." if is_locked else row.get("Audit_Proof_Note", ""),
                                "roles": row.get("Decision_Maker_Target_Roles", "VP HR, Administration, Procurement"),
                                "mail_deliverability": row.get("Mail_Server_Deliverability", "Pending Check"),
                                "is_locked": is_locked
                            })
                except Exception as csv_err:
                    logger.error("CSV fallback read failed: %s", csv_err)

            if user_role == "client":
                leads_list.sort(key=lambda x: (1 if x.get("is_locked") else 0))
            self.send_json(leads_list)
            return

        # 4. Root URL
        if self.path in ("/", "/index.html"):
            self.path = "/dashboard.html"

        return super().do_GET()

    def do_POST(self):
        logger.info("POST request received for %s", self.path)

        # 0. Auth: Login
        if self.path == "/api/auth/login":
            try:
                body = self.read_json_body()
                username = (body.get("username") or "").strip()
                password = body.get("password") or ""
                if not username or not password:
                    self.send_json({"status": "error", "message": "Username and password required."}, status_code=400)
                    return
                user = db.verify_user(username, password)
                if not user:
                    self.send_json({"status": "error", "message": "Invalid username or password."}, status_code=401)
                    return

                token = secrets.token_hex(24)
                session_data = {
                    "id": user["id"],
                    "username": user["username"],
                    "role": user["role"],
                    "max_unlocked_leads": user.get("max_unlocked_leads", 50),
                    "login_time": time.time()
                }
                SESSIONS[token] = session_data
                self.send_json({
                    "status": "success",
                    "message": "Login successful",
                    "token": token,
                    "user": session_data
                })
            except Exception as err:
                self.send_json({"status": "error", "message": str(err)}, status_code=500)
            return

        # 0.1 Auth: Logout
        if self.path == "/api/auth/logout":
            token = extract_auth_token(self)
            if token and token in SESSIONS:
                del SESSIONS[token]
            self.send_json({"status": "success", "message": "Logged out successfully."})
            return

        # 1. Start harvester (Admin Only)
        if self.path == "/api/harvester/start":
            session = get_session(self)
            if not session:
                self.send_json({"status": "error", "message": "Authentication required. Please sign in."}, status_code=401)
                return
            if session.get("role") != "admin":
                self.send_json({"status": "forbidden", "message": "Permission denied. Harvester control is restricted to administrators."}, status_code=403)
                return
            self.send_json(supervisor.start())
            return

        # 2. Stop harvester (Admin Only)
        if self.path == "/api/harvester/stop":
            session = get_session(self)
            if not session:
                self.send_json({"status": "error", "message": "Authentication required. Please sign in."}, status_code=401)
                return
            if session.get("role") != "admin":
                self.send_json({"status": "forbidden", "message": "Permission denied. Harvester control is restricted to administrators."}, status_code=403)
                return
            self.send_json(supervisor.stop())
            return

        # 3. Add or update venue
        if self.path == "/api/venues":
            try:
                new_venue = self.read_json_body()
                venue_id = new_venue.get("id") or re.sub(r"[^a-zA-Z0-9]", "", new_venue.get("name", "venue").lower())[:15]
                new_venue["id"] = venue_id
                if not new_venue.get("badge_class"):
                    new_venue["badge_class"] = f"badge-venue-{venue_id}"

                try:
                    db.save_venue(new_venue)
                except Exception as err:
                    logger.warning("DB venue save failed: %s", err)

                venues = get_venues_data()
                idx = next((i for i, v in enumerate(venues) if v.get("id") == venue_id), None)
                if idx is not None:
                    venues[idx] = new_venue
                else:
                    venues.append(new_venue)

                with open(VENUES_PATH, "w", encoding="utf-8") as f:
                    json.dump(venues, f, indent=2, ensure_ascii=False)

                self.send_json({"status": "success", "message": "Venue saved.", "venues": venues})
            except Exception as err:
                self.send_json({"status": "error", "message": str(err)}, status_code=500)
            return

        # 4. Delete venue
        if self.path == "/api/venues/delete":
            try:
                body = self.read_json_body()
                del_id = body.get("id")

                try:
                    db.delete_venue(del_id)
                except Exception as err:
                    logger.warning("DB venue delete failed: %s", err)

                venues = [v for v in get_venues_data() if v.get("id") != del_id]
                with open(VENUES_PATH, "w", encoding="utf-8") as f:
                    json.dump(venues, f, indent=2, ensure_ascii=False)

                self.send_json({"status": "success", "message": "Venue removed.", "venues": venues})
            except Exception as err:
                self.send_json({"status": "error", "message": str(err)}, status_code=500)
            return

        # 5. Update lead status
        if self.path == "/api/leads/update-status":
            try:
                body = self.read_json_body()
                lead_id = body.get("id")
                new_status = body.get("status", "New")
                notes = body.get("notes")
                meeting_scheduled_at = body.get("meeting_scheduled_at")
                contacted_at = body.get("contacted_at")
                if not contacted_at and new_status in ("Contacted", "Meet Scheduled", "Lead Declined"):
                    contacted_at = time.strftime("%Y-%m-%d %H:%M")
                db.update_lead_status(lead_id, new_status, notes, meeting_scheduled_at, contacted_at)
                self.send_json({"status": "success", "message": "Lead status updated."})
            except Exception as err:
                self.send_json({"status": "error", "message": str(err)}, status_code=500)
            return

        # 6. Remove (soft-delete) lead
        if self.path == "/api/leads/delete":
            session = get_session(self)
            if not session:
                self.send_json({"status": "error", "message": "Authentication required to remove leads."}, status_code=401)
                return
            try:
                body = self.read_json_body()
                lead_id = body.get("id")
                reason = body.get("reason", "Removed from active dashboard")
                if not lead_id:
                    self.send_json({"status": "error", "message": "Missing lead id."}, status_code=400)
                    return
                db.soft_delete_lead(lead_id, reason)
                self.send_json({"status": "success", "message": "Lead removed from active dashboard and moved to deleted section."})
            except Exception as err:
                self.send_json({"status": "error", "message": str(err)}, status_code=500)
            return

        # 7. Restore deleted lead
        if self.path == "/api/leads/restore":
            session = get_session(self)
            if not session:
                self.send_json({"status": "error", "message": "Authentication required to restore leads."}, status_code=401)
                return
            try:
                body = self.read_json_body()
                lead_id = body.get("id")
                if not lead_id:
                    self.send_json({"status": "error", "message": "Missing lead id."}, status_code=400)
                    return
                db.restore_lead(lead_id)
                self.send_json({"status": "success", "message": "Lead restored to active dashboard."})
            except Exception as err:
                self.send_json({"status": "error", "message": str(err)}, status_code=500)
            return

        self.send_response(404)
        self.end_headers()

class ThreadedServer(socketserver.ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True

def run():
    global PORT, HOST
    if len(sys.argv) > 1:
        try:
            PORT = int(sys.argv[1])
        except ValueError:
            pass
    server_address = (HOST, PORT)
    httpd = ThreadedServer(server_address, TathastuApiHandler)
    logger.info("Server started on http://%s:%d", HOST, PORT)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        logger.info("Server stopping on user interrupt.")
        httpd.server_close()

if __name__ == "__main__":
    run()
