import os
import sys
import time
import json
import re
import socket
import csv
import signal
import logging
from dataclasses import dataclass, asdict
from typing import Optional, Dict, Any, List, Set, Tuple
from urllib.parse import urlparse
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from datetime import datetime
import db

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S"
)
logger = logging.getLogger("pipeline")

# Ensure UTF-8 stdout/stderr on Windows consoles to prevent charmap crashes
if sys.stdout.encoding != 'utf-8':
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass
if sys.stderr.encoding != 'utf-8':
    try:
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

def is_unwanted_lead(url: str, title: str, snippet: str) -> Tuple[bool, str]:
    url_low = url.lower()
    title_low = title.lower()
    combined_low = f"{title_low} {snippet.lower()}"

    # 1. Foreign TLD and Non-Indian Geography Filter
    blocked_tlds = (".us", ".co.uk", ".gov.uk", ".com.au", ".ca", ".co.za", ".de", ".fr", ".eu", ".nz", ".com.sg")
    clean_url_base = url_low.split("?")[0].rstrip("/")
    if any(clean_url_base.endswith(tld) or f"{tld}/" in url_low for tld in blocked_tlds):
        return True, "foreign_tld_non_india"

    # Strict Foreign Destinations Filter (Even if 'India team' is mentioned, if destination is abroad, reject)
    foreign_destinations = [
        "hanoi", "halong bay", "vietnam", "bali", "indonesia", "langkawi", "malaysia",
        "phuket", "thailand", "amsterdam", "netherlands", "mexico city", "mexico",
        "hong kong", "denver", "colorado", "las vegas", "london, uk", "pattaya", "bangkok",
        "singapore", "dubai", "sydney", "california", "new york", "united states",
        "united kingdom", "florida", "texas", "melbourne", "new zealand"
    ]
    if any(fd in combined_low for fd in foreign_destinations):
        return True, "foreign_destination"

    # 2. Comedians / Entertainment / Stand-up sketches
    comedian_triggers = [
        "rahul subramanian", "rahulsubramanic", "standup comedy", "stand-up comedy",
        "stand up comedy", "comedy sketch", "every company offsite ever"
    ]
    if any(ct in combined_low or ct in url_low for ct in comedian_triggers):
        return True, "comedian_entertainment_sketch"

    # 3. Technical Coding Tutorials, Guides & LLM Blog Posts
    tech_tutorial_triggers = [
        "ollama", "langgraph", "pgvector", "postgresql", "starter pack to building",
        "rag chatbot", "local chatbot", "github.com", "tutorial: ", "a starter pack"
    ]
    if any(tt in combined_low for tt in tech_tutorial_triggers):
        return True, "tech_tutorial_or_coding_blog"

    # 4. Travel Agencies, Tour Operators, MICE Facilitators & Competitors
    travel_agency_triggers = [
        "paradise holidays", "paradiseholidaysofficial", "triphobo", "offsiteindia",
        "offsiteio", "skil events", "skilevents", "teambuildersindia", "dpholidays",
        "frozen woods retreats", "frozenwoodsretreats", "traveon", "thisisrochak",
        "bloggermonex", "crewtangle", "curate, manage and facilitate", "we curate",
        "dm us to plan", "dm to plan with us", "dm us to explore a retreat",
        "motivational speaker in india"
    ]
    if any(tat in combined_low or tat in url_low for tat in travel_agency_triggers):
        return True, "travel_agency_or_competitor_organizer"

    # 5. Ancient Archives Filter (Reject anything discussing 2008-2022 offsites)
    ancient_years = ["2008", "2015", "2016", "2017", "2018", "2019", "2020", "2021", "2022"]
    if any(re.search(r"\b" + re.escape(ay) + r"\b", combined_low) for ay in ancient_years):
        return True, "ancient_historical_archive"

    # 6. Block video sharing and consumer travel OTAs / booking portals
    blocked_domains = [
        "youtube.com", "youtu.be", "vimeo.com", "dailymotion.com", "tiktok.com",
        "tripadvisor.", "makemytrip.", "booking.com", "goibibo.com", "yatra.com",
        "holidify.com", "thrillophilia.com", "cleartrip.com", "agoda.com", "airbnb.",
        "aloharesorts.", "browntownresort.", "dellaresorts.", "treatresorts.", "mangotreeresorts.",
        "treemonks.", "hioffsite.", "teamtrip.", "dnaevents.", "techhrconference.", "whysummits.", "vendelux.",
        "sosparty.io", "showmaker.in", "skilevents.com", "eventscookie.com", "speakers.com",
        "camproxx.com", "thethoughtbulb.com", "tagglabs.com", "hire4event.com", "partyslate.com",
        "trebound.", "iceindia.", "shoppingcentresnext.", "destinationsinternational.",
        "indiacollectionsummit.", "cvent.com/en/blog", "pinterest.com",
        "justdial.", "sloshout.", "sulekha.", "indiamart.", "quikr.", "tradeindia.",
        "tourradar.", "naturesafariindia.", "themightyroar.", "sharadvats.",
        "safaricrafters.", "deltasafari.", "bigcatsindia.", "india-safaris.", "vanrajsafaris.",
        "safariindia.", "wildenthusiast.", "farandwild.travel", "starscapes.zone",
        "junglecampsindia.", "bandhavgarh.net", "tigersafari.net", "penchjunglecamp.",
        "tigersempire."
    ]
    url_no_hyphens = url_low.replace("-", "")
    if any(bd in url_low or bd.replace("-", "") in url_no_hyphens for bd in blocked_domains):
        return True, "blocked_domain_or_agency"

    if "facebook.com" in url_low and ("/videos/" in url_low or "/watch" in url_low or "/reel/" in url_low or "malodiaofficial" in url_low):
        return True, "social_video"

    # 7. Instagram Filter: Allow genuine corporate culture reels, reject competitor resort ads & personal picnics
    if "instagram.com" in url_low:
        if any(x in combined_low for x in ["book your stay", "call for tariff", "room booking", "picnic with family", "picnic fun", "holiday with family", "dm us to explore"]):
            return True, "instagram_promo_or_personal"
        # Must have corporate offsite or culture context
        if not any(x in combined_low for x in ["team offsite", "annual offsite", "leadership retreat", "startup", "technologies", "lifeat", "work culture", "team meet", "offsite", "retreat"]):
            return True, "instagram_unrelated"

    # 8. Block agency brochure paths & static corporate package pages
    blocked_path_patterns = [
        "/blog/", "/blogs/", "/insights/blogs/", "/pulse/", "/article/", "/articles/",
        "/guide/", "/guides/", "/ideas-", "-ideas-", "/how-to-", "/top-10", "/top-5",
        "/best-", "-best-", "-planning", "/mice", "/corporate-package", "/corporate-tour",
        "/corporate-event", "/itineraries/", "/itinerary/"
    ]
    if any(bp in url_low for bp in blocked_path_patterns) and "linkedin.com" not in url_low and "instagram.com" not in url_low:
        return True, "blog_guide_or_brochure_url"

    # 9. Block Vendor Marketing Brochure Vocabulary (Brochure Fingerprint)
    brochure_phrases = [
        "custom quote", "enquire now", "our packages include", "inclusions & exclusions",
        "inclusions and exclusions", "tariff per night", "book your stay", "call for bookings",
        "per person basis", "why choose us for your offsite"
    ]
    matched_phrases = sum(1 for phrase in brochure_phrases if phrase in combined_low)
    if matched_phrases >= 2 and "linkedin.com" not in url_low and "instagram.com" not in url_low:
        return True, "vendor_marketing_brochure"

    # 10. Block listicle / planning guide titles, directories, and vendor marketing pitches
    blocked_title_keywords = [
        "budget planning guide", "planning guide", "ideas & planning", "ideas for",
        "offsite ideas", "top 10 ", "top 5 ", "top 7 ", "best corporate offsite",
        "best destinations", "best locations", "best places", "destinations in india",
        "places to visit", "checklist", "the cro's playbook", "playbook for",
        "entertainers: a", "how to plan", "how to organize", "why you should plan",
        "picnic", "shuruat kaise", "shuruat", "kaise hogi", "complete guide", "the complete 2026",
        "events and conferences", "conferences and events", "conferences 2026", "summits to attend",
        "near me", "digital marketing", "marketing company", "marketing services",
        "event management company", "event management in", "team outing resorts", "top 40 resort", "top 12 team"
    ]
    if any(kw in title_low for kw in blocked_title_keywords):
        return True, "guide_listicle_title"

    return False, ""

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

def resolve_path(filename: str) -> str:
    for candidate in [
        os.path.join(BASE_DIR, "config", filename),
        os.path.join(BASE_DIR, filename)
    ]:
        if os.path.exists(candidate):
            return candidate
    return os.path.join(BASE_DIR, "config", filename)

def load_settings() -> Tuple[Dict[str, Any], Dict[str, str]]:
    cfg_path = resolve_path("config.json")
    if not os.path.exists(cfg_path):
        raise FileNotFoundError(f"Configuration file not found: {cfg_path}")
    with open(cfg_path, "r", encoding="utf-8") as f:
        config = json.load(f)

    env_path = resolve_path(".env")
    creds = {}
    if os.path.exists(env_path):
        with open(env_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    creds[k.strip()] = v.strip().strip("'\"")

    return config, creds

@dataclass
class Lead:
    lead_id: str
    company_name: str
    event_title: str
    event_year: str
    confirmed_delegates: str
    delegate_count: Optional[int]
    verification_status: str
    event_dates: str
    event_location: str
    corporate_domain: str
    decision_maker_roles: str
    mail_deliverability: str
    quality_score: int
    audit_status: str
    audit_proof_note: str
    source_url: str
    snippet_evidence: str
    category: str
    deal_value: str
    recommended_venue_id: str
    discovered_at: str

class HttpClient:
    def __init__(self, retries: int = 2, backoff_factor: float = 0.5):
        self.session = requests.Session()
        retry_strategy = Retry(
            total=retries,
            backoff_factor=backoff_factor,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["GET", "POST"]
        )
        adapter = HTTPAdapter(max_retries=retry_strategy, pool_connections=10, pool_maxsize=20)
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)

class SerperSearcher:
    def __init__(self, api_key: str, endpoint: str, http_client: HttpClient):
        self.api_key = api_key
        self.endpoint = endpoint
        self.session = http_client.session

    def search(self, query: str, num_results: int = 10, page: int = 1, timeout: int = 10) -> List[Dict[str, Any]]:
        headers = {
            "X-API-KEY": self.api_key,
            "Content-Type": "application/json"
        }
        payload = {
            "q": query,
            "gl": "in",
            "hl": "en",
            "num": num_results,
            "page": page
        }
        res = self.session.post(self.endpoint, headers=headers, json=payload, timeout=timeout)
        if res.status_code != 200:
            logger.warning("Serper returned status %d for query: %s", res.status_code, query)
            return []
        data = res.json()
        return data.get("organic", [])

class JinaReader:
    def __init__(self, api_key: Optional[str], prefix: str, http_client: HttpClient):
        self.api_key = api_key
        self.prefix = prefix
        self.session = requests.Session()

    def fetch_markdown(self, url: str, timeout: int = 3) -> Optional[str]:
        if not self.api_key:
            return None
        target_url = f"{self.prefix}{url}"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Accept": "text/plain",
            "X-No-Cache": "true"
        }
        try:
            res = self.session.get(target_url, headers=headers, timeout=timeout)
            if res.status_code == 200 and len(res.text) > 150:
                return res.text[:6000]
        except Exception:
            pass
        return None

class LeadParser:
    def __init__(self, target_cities: List[str], categories: List[Dict[str, Any]], gemini_key: Optional[str] = None):
        self.cities = target_cities
        self.categories = categories
        self.gemini_key = gemini_key

    def clean_domain(self, url: str) -> str:
        try:
            netloc = urlparse(url).netloc.lower()
            if netloc.startswith("www."):
                netloc = netloc[4:]
            blocked = ("linkedin.com", "facebook.com", "instagram.com", "youtube.com", "twitter.com", "x.com", "medium.com")
            if any(b in netloc for b in blocked):
                return "corporate-domain-pending.com"
            return netloc
        except Exception:
            return "corporate-domain-pending.com"

    def check_dns(self, domain: str) -> str:
        if not domain or "pending" in domain or "." not in domain:
            return "[PENDING] Verification Pending"
        try:
            old_to = socket.getdefaulttimeout()
            socket.setdefaulttimeout(0.5)
            socket.getaddrinfo(domain, 80, socket.AF_INET, socket.SOCK_STREAM)
            socket.setdefaulttimeout(old_to)
            return "[ACTIVE] Live Domain (DNS Active)"
        except Exception:
            return "[TIMEOUT] Domain Lookup Timed Out"

    def parse(self, title: str, snippet: str, raw_text: str, url: str) -> Optional[Dict[str, Any]]:
        combined = f"{title} | {snippet} | {raw_text[:3000]}"
        combined_low = combined.lower()

        # Reject foreign locations immediately
        foreign_spots = [
            "hanoi", "halong bay", "vietnam", "bali", "indonesia", "langkawi", "malaysia",
            "phuket", "thailand", "amsterdam", "netherlands", "mexico city", "mexico",
            "hong kong", "denver", "colorado", "las vegas", "london, uk", "pattaya", "bangkok",
            "singapore", "dubai", "sydney", "california", "new york", "united states",
            "united kingdom", "florida", "texas", "melbourne", "new zealand"
        ]
        if any(fs in combined_low for fs in foreign_spots):
            return None

        # Year detection (Supports 2023 onwards)
        year = "2026"
        for y_candidate in ["2026", "2025", "2024", "2023", "2027"]:
            if y_candidate in title:
                year = y_candidate
                break
            elif y_candidate in combined:
                year = y_candidate
                break

        # Delegate headcount
        del_count = None
        patterns = [
            r"(\d{2,4})\s*(?:\+|plus)?\s*(?:delegates|attendees|participants|team members|partners|dealers|distributors|executives|guests|employees|leaders|members|managers|cxos)",
            r"(?:bringing together|welcomed|attended by|hosted over|gathering of|presence of|offsite of|meet of)\s*(\d{2,4})",
            r"(\d{2,4})\s*-\s*(\d{2,4})\s*(?:delegates|attendees|participants|dealers|executives)",
            r"(?:over|more than|approximately|approx\.?)\s*(\d{2,4})\s*(?:delegates|attendees|participants|dealers|executives)"
        ]
        for pat in patterns:
            match = re.search(pat, combined, re.IGNORECASE)
            if match:
                candidate = int(match.group(1))
                if candidate in (2023, 2024, 2025, 2026, 2027, 2028, 2029, 2030):
                    continue
                del_count = candidate
                break

        # Company name extraction
        clean_title = title.split("|")[0].split(" - ")[0].split(" – ")[0].strip()
        comp = ""

        # A. Look for corporate names mentioned before offsite/retreat in snippet or title
        m_comp_text = re.search(r"\b([A-Z][a-zA-Z0-9&.\s]{2,28}?)\s+(?:team offsite|annual offsite|offsite in|offsite at|leadership retreat|annual retreat)", combined)
        if m_comp_text:
            cand = m_comp_text.group(1).strip()
            if cand.lower() not in ["our", "my", "the", "an", "this", "first", "amazing", "great", "recent", "we hosted our"]:
                comp = cand

        # B. LinkedIn Company extraction
        if not comp and ("linkedin.com/posts/" in url or "linkedin.com/company/" in url):
            m = re.search(r"linkedin\.com/(?:posts|company)/([a-zA-Z0-9_\-]+)", url)
            if m:
                cand = m.group(1).split("_")[0].replace("-", " ").title()
                # Clean numeric suffixes from personal handles
                cand_clean = re.sub(r"\s+\d+[a-zA-Z0-9]*$", "", cand).strip()
                if cand_clean and cand_clean.lower() not in ["activity", "post", "posts"]:
                    comp = cand_clean

        # C. Instagram / Social Company extraction from snippet
        if not comp and ("instagram.com" in url or "twitter.com" in url or "x.com" in url):
            m_insta = re.search(r"(?:for|at)\s+([A-Z][a-zA-Z0-9&.\s]{2,25})'s\s+(?:team|annual)", combined, re.IGNORECASE)
            if not m_insta:
                m_insta = re.search(r"team\s+at\s+([A-Z][a-zA-Z0-9&.\s]{2,25})\s+enjoying", combined, re.IGNORECASE)
            if not m_insta:
                m_insta = re.search(r"([A-Z][a-zA-Z0-9&.\s]{2,25})\s+(?:Technologies|Solutions|Software|Enterprises|Motors|Mobility)", combined, re.IGNORECASE)
            if not m_insta:
                m_insta = re.search(r"\b(Microsoft|Appinventiv|Witzeal|Credgenics|Spedition|Sodexo|Euronics|Zomato|Swiggy|Mamaearth|Honasa|Gevme|Snapsight|Grexa|OnePay|Loop AI)\b", combined, re.IGNORECASE)
            if m_insta:
                comp = m_insta.group(1).strip()

        # D. Twitter / X handle extraction
        if not comp and ("twitter.com" in url or "x.com" in url):
            m_tw = re.search(r"(?:twitter\.com|x\.com)/([a-zA-Z0-9_]+)", url)
            if m_tw and m_tw.group(1).lower() not in ["status", "hashtag", "i", "home", "explore"]:
                comp = m_tw.group(1).replace("_", " ").title()

        # E. Facebook page extraction
        if not comp and "facebook.com" in url:
            m_fb = re.search(r"facebook\.com/([a-zA-Z0-9_.]+)", url)
            if m_fb and m_fb.group(1).lower() not in ["watch", "groups", "share", "events", "posts"]:
                comp = m_fb.group(1).replace(".", " ").replace("_", " ").title()

        # F. Title company suffix matching
        if not comp:
            comp_match = re.search(r"([A-Z][a-zA-Z0-9&.\s]{2,30})\s*(?:Limited|Ltd|Pvt|Private|Motors|Energy|Technologies|Technology|Infra|Pharma|Cement|Steel|Bank|Holdings|Solutions|Ventures|Group|Enterprises|Industries|Chemicals|Hospitality|Retail|Logistics|Software|Labs|Systems|Networks|Capital|Fintech)", clean_title)
            if comp_match:
                comp = comp_match.group(0).strip()

        # G. Domain fallback with strict venue/agency exclusion
        domain = self.clean_domain(url)
        if not comp and domain and "pending" not in domain:
            dom_root = domain.split(".")[0].replace("-", " ").replace("_", " ").title()
            venue_blacklist = ("events", "blog", "news", "corporate", "info", "india", "hotel", "hotels", "resort", "resorts", "camp", "camps", "lodge", "lodges", "safari", "safaris", "tours", "travel", "mice", "stay", "homestay")
            if dom_root.lower() not in venue_blacklist and len(dom_root) >= 3:
                comp = dom_root

        # Zero-Default Policy: Disqualify leads without a recognized company or verified host
        if not comp:
            return None

        # Reject competitor venues and travel agencies appearing as company host
        comp_l = comp.lower()
        if any(term in comp_l for term in ["resort", "hotel", "jungle camp", "camp", "lodge", "safari tour", "tours", "travel agent"]):
            return None

        if comp_l in ("corporate enterprise", "save the date", "top 10", "top 5", "best corporate offsite"):
            return None

        ev_title = clean_title[:62] + "..." if len(clean_title) > 65 else clean_title

        # Dates extraction (Zero-Default for open web pages)
        dates_match = re.search(r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s*(?:\d{1,2}(?:st|nd|rd|th)?)?(?:\s*-\s*\d{1,2})?,?\s*(?:2025|2026|2027)?\b", combined, re.IGNORECASE)
        if dates_match:
            ev_dates = dates_match.group(0)
        elif any(social in url for social in ["linkedin.com", "instagram.com", "twitter.com", "x.com", "facebook.com", "medium.com"]):
            ev_dates = f"Recent Offsite ({year})"
        elif del_count is not None:
            ev_dates = f"Annual Offsite ({year})"
        else:
            # Open web page without dates and without delegate count is rejected!
            return None

        # Location matching
        ev_loc = "Pan-India"
        for city in self.cities:
            if re.search(r"\b" + re.escape(city) + r"\b", combined, re.IGNORECASE):
                ev_loc = city
                break

        domain = self.clean_domain(url)
        if "corporate-domain-pending" in domain:
            slug = re.sub(r"[^a-zA-Z0-9]", "", comp.lower())
            domain = f"{slug}.com" if slug else "corporate-group.in"

        # Quality score
        q_score = 65
        if del_count:
            q_score += 25 if del_count >= 100 else 15
        if any(term in combined.lower() for term in ["resort", "retreat", "offsite", "sales meet", "dealer meet", "leadership", "getaway"]):
            q_score += 10
        if year == "2026":
            q_score += 5
        q_score = min(q_score, 98)

        # Verification audit
        audit_notes = []
        audit_passed = True
        if del_count is not None:
            if str(del_count) in raw_text or str(del_count) in snippet:
                del_status = f"[VERIFIED] '{del_count}' found in source text"
                audit_notes.append(f"Headcount {del_count} verified.")
            else:
                del_status = f"[ESTIMATE] '{del_count}' inferred from context"
                audit_notes.append(f"Headcount {del_count} inferred.")
                audit_passed = False
        else:
            del_status = "[UNSPECIFIED] Unstated headcount"
            audit_notes.append("Headcount unstated in snippet.")

        prefix = comp.split()[0].lower() if comp else ""
        if prefix and len(prefix) > 2 and (prefix in raw_text.lower() or prefix in snippet.lower()):
            audit_notes.append(f"Host '{comp}' corroborated.")
        else:
            audit_notes.append("Host entity flagged for validation.")

        audit_label = "PASSED" if audit_passed else "FLAGGED FOR REVIEW"

        # Classification
        text_lower = f"{comp} {ev_title} {snippet}".lower()
        text_norm = re.sub(r"['’\`]", "", text_lower)
        cat_key = "other"
        for c in self.categories:
            for kw in c.get("keywords", []):
                kw_clean = re.sub(r"['’\`]", "", kw.lower())
                pattern = r"\b" + re.escape(kw_clean) + r"\b"
                if re.search(pattern, text_norm):
                    cat_key = c["key"]
                    break
            if cat_key != "other":
                break

        # Deal valuation and resort recommendation
        if del_count and del_count >= 150:
            deal_val = "INR 35L - 60L"
            rec_venue = "pench"
        elif del_count and del_count >= 75:
            deal_val = "INR 20L - 35L"
            rec_venue = "pench"
        elif del_count and del_count >= 25:
            deal_val = "INR 12L - 22L"
            rec_venue = "tadoba" if cat_key == "auto" else "kanha"
        else:
            deal_val = "INR 8L - 15L"
            rec_venue = "kanha" if cat_key in ("cxo", "bfsi") else "pench"

        return {
            "company_name": comp,
            "event_title": ev_title,
            "event_year": year,
            "confirmed_delegates": str(del_count) if del_count else "Unstated",
            "delegate_count": del_count,
            "verification_status": del_status,
            "event_dates": ev_dates,
            "event_location": ev_loc,
            "corporate_domain": domain,
            "mail_deliverability": self.check_dns(domain),
            "quality_score": q_score,
            "audit_status": audit_label,
            "audit_proof_note": " | ".join(audit_notes),
            "category": cat_key,
            "deal_value": deal_val,
            "recommended_venue_id": rec_venue
        }

class LeadStorage:
    def __init__(self, csv_path: str, csv_headers: List[str]):
        self.csv_path = csv_path
        self.csv_headers = csv_headers
        self.max_id_num = 0
        try:
            self.seen_urls = db.get_seen_urls()
            self.total_leads = db.get_leads_count(active_only=False)
            self.max_id_num = db.get_max_lead_number()
            logger.info("Loaded %d existing records from SQL database (highest ID: %d).", self.total_leads, self.max_id_num)
        except Exception as db_err:
            logger.warning("Could not load from SQL (%s), falling back to CSV.", db_err)
            if os.path.exists(self.csv_path) and os.path.getsize(self.csv_path) > 0:
                try:
                    with open(self.csv_path, "r", encoding="utf-8-sig") as f:
                        reader = csv.DictReader(f)
                        for row in reader:
                            self.total_leads += 1
                            u = row.get("Source_Citation_URL", "").strip()
                            if u:
                                self.seen_urls.add(u)
                    logger.info("Loaded %d existing records from CSV.", self.total_leads)
                except Exception as err:
                    logger.warning("Error reading CSV baseline: %s", err)

        if not os.path.exists(self.csv_path) or os.path.getsize(self.csv_path) == 0:
            with open(self.csv_path, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.DictWriter(f, fieldnames=self.csv_headers)
                writer.writeheader()

    def is_seen(self, url: str) -> bool:
        return url in self.seen_urls

    def save_lead(self, lead: Lead):
        self.seen_urls.add(lead.source_url)
        self.total_leads += 1

        # 1. Append to CSV
        safe_url = lead.source_url.replace('"', '""')
        link_formula = f'=HYPERLINK("{safe_url}", "Click to View Source")'

        row = {
            "Lead_ID": lead.lead_id,
            "Company_Name": lead.company_name,
            "Event_Title": lead.event_title,
            "Clickable_Source_Link": link_formula,
            "Event_Year": lead.event_year,
            "Confirmed_Delegates": lead.confirmed_delegates,
            "Delegates_Verification_Status": lead.verification_status,
            "Event_Dates_or_Month": lead.event_dates,
            "Event_Location": lead.event_location,
            "Corporate_Domain": lead.corporate_domain,
            "Decision_Maker_Target_Roles": lead.decision_maker_roles,
            "Mail_Server_Deliverability": lead.mail_deliverability,
            "Quality_Score": f"{lead.quality_score}/100",
            "Audit_Status": lead.audit_status,
            "Audit_Proof_Note": lead.audit_proof_note,
            "Source_Citation_URL": lead.source_url,
            "Snippet_Evidence": lead.snippet_evidence,
            "Discovered_At": lead.discovered_at
        }

        with open(self.csv_path, "a", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=self.csv_headers)
            writer.writerow(row)

        # Mirror row to root workspace CSV if different path
        root_csv = os.path.join(BASE_DIR, os.path.basename(self.csv_path))
        if os.path.abspath(root_csv) != os.path.abspath(self.csv_path):
            try:
                with open(root_csv, "a", newline="", encoding="utf-8-sig") as f_root:
                    writer_root = csv.DictWriter(f_root, fieldnames=self.csv_headers)
                    writer_root.writerow(row)
            except Exception:
                pass

        # 2. Synchronize to SQL Database
        try:
            db.insert_lead({
                "id": lead.lead_id,
                "company_name": lead.company_name,
                "event_title": lead.event_title,
                "event_year": int(lead.event_year) if lead.event_year.isdigit() else 2026,
                "confirmed_delegates": lead.confirmed_delegates,
                "delegate_count": lead.delegate_count,
                "delegates_verification_status": lead.verification_status,
                "event_dates_or_month": lead.event_dates,
                "event_location": lead.event_location,
                "corporate_domain": lead.corporate_domain,
                "decision_maker_target_roles": lead.decision_maker_roles,
                "mail_server_deliverability": lead.mail_deliverability,
                "quality_score": lead.quality_score,
                "audit_status": lead.audit_status,
                "audit_proof_note": lead.audit_proof_note,
                "source_citation_url": lead.source_url,
                "snippet_evidence": lead.snippet_evidence,
                "category": lead.category,
                "deal_value": lead.deal_value,
                "recommended_venue_id": lead.recommended_venue_id,
                "contact_status": "New",
                "is_deleted": 0,
                "discovered_at": lead.discovered_at
            })
        except Exception as err:
            logger.warning("Could not sync lead %s to SQL: %s", lead.lead_id, err)

class PipelineEngine:
    def __init__(self):
        self.config, self.creds = load_settings()
        self.http_client = HttpClient()

        serper_key = self.creds.get("SERPER_API_KEY")
        if not serper_key:
            logger.error("SERPER_API_KEY missing in .env")
            sys.exit(1)

        self.searcher = SerperSearcher(
            api_key=serper_key,
            endpoint=self.config["pipeline"]["serper_endpoint"],
            http_client=self.http_client
        )
        self.reader = JinaReader(
            api_key=self.creds.get("JINA_API_KEY"),
            prefix=self.config["pipeline"]["jina_reader_prefix"],
            http_client=self.http_client
        )
        self.parser = LeadParser(
            target_cities=self.config["target_cities"],
            categories=self.config["categories"],
            gemini_key=self.creds.get("GEMINI_API_KEY")
        )

        csv_file = resolve_path(self.config["storage"]["csv_filename"])
        self.storage = LeadStorage(csv_path=csv_file, csv_headers=self.config["csv_headers"])
        self.is_running = True

        signal.signal(signal.SIGINT, self._handle_signal)
        signal.signal(signal.SIGTERM, self._handle_signal)

    def _handle_signal(self, signum, frame):
        sig_name = "SIGTERM" if signum == signal.SIGTERM else "SIGINT"
        logger.info("Received %s. Shutting down after current record.", sig_name)
        self.is_running = False

    def build_queries(self) -> List[str]:
        curr = time.localtime().tm_year
        prev = curr - 1
        templates = self.config.get("query_templates", [])
        return [tpl.format(curr_year=curr, prev_year=prev) for tpl in templates]

    def run(self):
        queries = self.build_queries()
        pipe_cfg = self.config["pipeline"]
        max_pages = pipe_cfg.get("max_pages_per_query", 2)
        target_leads = pipe_cfg.get("target_lead_count", 1000)
        session_leads = 0
        cycle = 1

        logger.info("Pipeline started with %d query patterns. Target: %d+ leads (max pages: %d).", len(queries), target_leads, max_pages)

        while self.is_running:
            logger.info("Starting execution cycle %d.", cycle)

            for idx, q in enumerate(queries, 1):
                if not self.is_running:
                    break

                for page in range(1, max_pages + 1):
                    if not self.is_running:
                        break

                    page_suffix = f" [Page {page}/{max_pages}]" if max_pages > 1 else ""
                    print(f'[QUERY {idx}/{len(queries)}]{page_suffix} : "{q}"', flush=True)

                    try:
                        organic = self.searcher.search(
                            query=q,
                            num_results=pipe_cfg.get("results_per_query", 10),
                            page=page,
                            timeout=pipe_cfg.get("request_timeout_seconds", 10)
                        )
                    except Exception as err:
                        logger.error("Search query failed on page %d: %s", page, err)
                        break

                    if not organic:
                        break

                    page_new_leads = 0

                    for item in organic:
                        if not self.is_running:
                            break

                        url = item.get("link", "").strip()
                        title = item.get("title", "").strip()
                        snippet = item.get("snippet", "").strip()

                        if not url or self.storage.is_seen(url):
                            continue

                        # Filter auth/social endpoints
                        if any(x in url for x in ["instagram.com/accounts/login", "facebook.com/login", "twitter.com/login", "linkedin.com/login"]):
                            continue

                        unwanted, reason = is_unwanted_lead(url, title, snippet)
                        if unwanted:
                            logger.debug("Skipping unwanted source (%s): %s", reason, url)
                            continue

                        raw_text = snippet
                        keywords = ("delegate", "attendee", "conclave", "annual meet", "dealer meet", "distributor", "retreat", "offsite", "summit")
                        if any(kw in snippet.lower() for kw in keywords):
                            fetched = self.reader.fetch_markdown(url, timeout=pipe_cfg.get("jina_timeout_seconds", 6))
                            if fetched:
                                raw_text = fetched

                        parsed = self.parser.parse(title, snippet, raw_text, url)
                        if not parsed:
                            continue
                        # Reject empty or generic non-leads
                        if parsed["company_name"] in ("Corporate Enterprise", "Top 10", "Best Corporate") and not parsed["delegate_count"]:
                            continue
                        now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
                        self.storage.max_id_num += 1
                        lead_id = f"TAT-LEAD-{self.storage.max_id_num:03d}"

                        lead_obj = Lead(
                            lead_id=lead_id,
                            company_name=parsed["company_name"],
                            event_title=parsed["event_title"],
                            event_year=parsed["event_year"],
                            confirmed_delegates=parsed["confirmed_delegates"],
                            delegate_count=parsed["delegate_count"],
                            verification_status=parsed["verification_status"],
                            event_dates=parsed["event_dates"],
                            event_location=parsed["event_location"],
                            corporate_domain=parsed["corporate_domain"],
                            decision_maker_roles="VP Human Resources, Head of Administration, Procurement Lead",
                            mail_deliverability=parsed["mail_deliverability"],
                            quality_score=parsed["quality_score"],
                            audit_status=parsed["audit_status"],
                            audit_proof_note=parsed["audit_proof_note"],
                            source_url=url,
                            snippet_evidence=snippet.replace("\n", " ")[:200],
                            category=parsed["category"],
                            deal_value=parsed["deal_value"],
                            recommended_venue_id=parsed["recommended_venue_id"],
                            discovered_at=now_str
                        )

                        self.storage.save_lead(lead_obj)
                        session_leads += 1
                        page_new_leads += 1

                        status_flag = "PASS" if lead_obj.audit_status == "PASSED" else "REVW"
                        pax_str = f"{lead_obj.delegate_count} pax" if lead_obj.delegate_count else "Open"
                        safe_comp = lead_obj.company_name[:24].encode('ascii', 'replace').decode('ascii')
                        safe_loc = lead_obj.event_location[:12].encode('ascii', 'replace').decode('ascii')
                        print(f"  [SAVED #{self.storage.total_leads:03d}] [{status_flag}] [{lead_obj.event_year}] {safe_comp:<24} | {pax_str:<10} | {safe_loc:<12} | Score: {lead_obj.quality_score}", flush=True)

                    # If page 1 had zero new leads, all results on this query are already harvested; move to next query
                    if page == 1 and page_new_leads == 0:
                        break

                    time.sleep(pipe_cfg.get("delay_between_queries_seconds", 1))

            cycle += 1
            if self.is_running:
                delay = pipe_cfg.get("delay_between_cycles_seconds", 10)
                logger.info("Cycle finished. Pausing %d seconds before next iteration.", delay)
                for _ in range(delay):
                    if not self.is_running:
                        break
                    time.sleep(1)

        logger.info("Pipeline stopped cleanly. Total records: %d (Session: +%d)", self.storage.total_leads, session_leads)

def main():
    engine = PipelineEngine()
    engine.run()

if __name__ == "__main__":
    main()
