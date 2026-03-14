#!/usr/bin/env python3
"""
Private News Aggregator - Backend Server
Fetches RSS feeds, classifies narratives, serves the frontend.
"""

import http.server
import json
import os
import re
import hashlib
import urllib.request
import urllib.error
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

PORT = 8888
DATA_DIR = Path(__file__).parent / "data"
NEWS_FILE = DATA_DIR / "news.json"
PREFS_FILE = DATA_DIR / "preferences.json"
READ_FILE = DATA_DIR / "read.json"

# RSS Feed sources
FEEDS = {
    "ct24": {
        "name": "ČT24",
        "url": "https://ct24.ceskatelevize.cz/rss/hlavni-zpravy",
        "country": "CZ",
        "category": "general"
    },
    "kurzy": {
        "name": "Kurzy.cz",
        "url": "https://www.kurzy.cz/rss/novinky.xml",
        "country": "CZ",
        "category": "finance"
    },
    "kryptonovinky": {
        "name": "Kryptonovinky",
        "url": "https://kryptonovinky.cz/feed/",
        "country": "CZ",
        "category": "crypto"
    },
    "axios": {
        "name": "Axios",
        "url": "https://api.axios.com/feed/",
        "country": "US",
        "category": "general"
    },
    "politico_eu": {
        "name": "Politico EU",
        "url": "https://www.politico.eu/feed/",
        "country": "EU",
        "category": "politics"
    },
    "aljazeera": {
        "name": "Al Jazeera",
        "url": "https://www.aljazeera.com/xml/rss/all.xml",
        "country": "INTL",
        "category": "general"
    },
    "reuters": {
        "name": "Reuters",
        "url": "https://www.reutersagency.com/feed/",
        "country": "INTL",
        "category": "general"
    },
    "bbc": {
        "name": "BBC World",
        "url": "https://feeds.bbci.co.uk/news/world/rss.xml",
        "country": "INTL",
        "category": "general"
    }
}

# Narrative classification keywords
NARRATIVE_KEYWORDS = {
    "pro-european": [
        "european union", "eu integration", "eu cooperation", "brussels",
        "single market", "european solidarity", "eu funding", "erasmus",
        "schengen", "european parliament", "eu commission",
        "evropská unie", "eu integrace", "evropská spolupráce",
        "jednotný trh", "evropská solidarita", "eu fondy"
    ],
    "eurosceptic": [
        "eu bureaucracy", "sovereignty", "brexit", "eu overreach",
        "national identity", "eu regulation", "eu diktat",
        "suverenita", "eu byrokracie", "národní identita",
        "eu regulace"
    ],
    "liberal": [
        "human rights", "democracy", "freedom of speech", "equality",
        "progressive", "reform", "transparency", "civil liberties",
        "lidská práva", "demokracie", "svoboda slova", "rovnost",
        "progresivní", "reforma", "transparentnost"
    ],
    "conservative": [
        "traditional values", "family values", "national security",
        "law and order", "fiscal responsibility", "heritage",
        "tradiční hodnoty", "rodinné hodnoty", "národní bezpečnost",
        "právo a pořádek", "rozpočtová odpovědnost"
    ],
    "populist": [
        "elite", "establishment", "the people", "corrupt",
        "mainstream media", "deep state", "rigged",
        "elita", "establishment", "lid", "zkorumpovaný",
        "mainstreamová média"
    ],
    "neutral": []  # Default if no strong signals
}


def classify_narrative(title, summary):
    """Classify news item narrative based on keyword matching."""
    text = (title + " " + summary).lower()
    scores = {}
    for narrative, keywords in NARRATIVE_KEYWORDS.items():
        if narrative == "neutral":
            continue
        score = sum(1 for kw in keywords if kw in text)
        if score > 0:
            scores[narrative] = score

    if not scores:
        return "neutral"

    return max(scores, key=scores.get)


def generate_id(title, link):
    """Generate a stable ID for a news item."""
    return hashlib.md5((title + link).encode()).hexdigest()[:12]


def load_json(path, default=None):
    if default is None:
        default = {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def parse_rss(xml_text, source_id, source_info):
    """Parse RSS/Atom XML and return list of news items."""
    items = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return items

    # Handle RSS 2.0
    ns = {"atom": "http://www.w3.org/2005/Atom",
          "dc": "http://purl.org/dc/elements/1.1/",
          "content": "http://purl.org/rss/1.0/modules/content/"}

    # Try RSS 2.0 format
    rss_items = root.findall(".//item")
    # Try Atom format
    if not rss_items:
        rss_items = root.findall(".//{http://www.w3.org/2005/Atom}entry")

    for item in rss_items:
        title = ""
        link = ""
        summary = ""
        pub_date = ""

        # RSS 2.0
        t = item.find("title")
        if t is None:
            t = item.find("{http://www.w3.org/2005/Atom}title")
        if t is not None and t.text:
            title = t.text.strip()

        l = item.find("link")
        if l is not None:
            link = l.text.strip() if l.text else l.get("href", "")
        else:
            l = item.find("{http://www.w3.org/2005/Atom}link")
            if l is not None:
                link = l.get("href", "")

        d = item.find("description")
        if d is None:
            d = item.find("{http://www.w3.org/2005/Atom}summary")
        if d is None:
            d = item.find("{http://www.w3.org/2005/Atom}content")
        if d is not None and d.text:
            summary = re.sub(r"<[^>]+>", "", d.text).strip()[:300]

        pd = item.find("pubDate")
        if pd is None:
            pd = item.find("{http://www.w3.org/2005/Atom}published")
        if pd is None:
            pd = item.find("{http://www.w3.org/2005/Atom}updated")
        if pd is None:
            pd = item.find("{http://purl.org/dc/elements/1.1/}date")
        if pd is not None and pd.text:
            pub_date = pd.text.strip()

        if title and link:
            news_id = generate_id(title, link)
            narrative = classify_narrative(title, summary)
            items.append({
                "id": news_id,
                "title": title,
                "summary": summary,
                "link": link,
                "pub_date": pub_date,
                "source_id": source_id,
                "source_name": source_info["name"],
                "country": source_info["country"],
                "category": source_info["category"],
                "narrative": narrative,
                "fetched_at": datetime.now(timezone.utc).isoformat()
            })

    return items


def fetch_feed(source_id, source_info):
    """Fetch a single RSS feed."""
    url = source_info["url"]
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": "PrivateNewsAggregator/1.0"
        })
        with urllib.request.urlopen(req, timeout=10) as resp:
            xml_text = resp.read().decode("utf-8", errors="replace")
        return parse_rss(xml_text, source_id, source_info)
    except Exception as e:
        print(f"  Error fetching {source_id}: {e}")
        return []


def fetch_all_feeds():
    """Fetch all RSS feeds, merge with existing, apply preferences."""
    print("Fetching feeds...")
    read_ids = set(load_json(READ_FILE, []))
    prefs = load_json(PREFS_FILE, {"upvoted_sources": {}, "downvoted_sources": {},
                                     "upvoted_categories": {}, "downvoted_categories": {}})
    existing = load_json(NEWS_FILE, [])
    existing_ids = {item["id"] for item in existing}

    new_items = []
    for source_id, source_info in FEEDS.items():
        items = fetch_feed(source_id, source_info)
        for item in items:
            if item["id"] not in existing_ids and item["id"] not in read_ids:
                new_items.append(item)
                existing_ids.add(item["id"])
        print(f"  {source_info['name']}: {len(items)} items ({sum(1 for i in items if i['id'] not in read_ids)} new)")

    # Compute priority scores
    all_items = existing + new_items
    for item in all_items:
        score = 0
        src = item.get("source_id", "")
        cat = item.get("category", "")
        nar = item.get("narrative", "")

        # Source preference
        score += prefs.get("upvoted_sources", {}).get(src, 0) * 2
        score -= prefs.get("downvoted_sources", {}).get(src, 0) * 2

        # Category preference
        score += prefs.get("upvoted_categories", {}).get(cat, 0)
        score -= prefs.get("downvoted_categories", {}).get(cat, 0)

        # Narrative preference
        score += prefs.get("upvoted_narratives", {}).get(nar, 0)
        score -= prefs.get("downvoted_narratives", {}).get(nar, 0)

        item["priority_score"] = score

    # Remove read items
    all_items = [i for i in all_items if i["id"] not in read_ids]

    # Sort by priority score (desc), then by fetch time (desc)
    all_items.sort(key=lambda x: (x.get("priority_score", 0), x.get("fetched_at", "")), reverse=True)

    save_json(NEWS_FILE, all_items)
    print(f"Total unread items: {len(all_items)}")
    return all_items


class NewsHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(Path(__file__).parent), **kwargs)

    def do_GET(self):
        if self.path == "/api/news":
            self.send_json(load_json(NEWS_FILE, []))
        elif self.path == "/api/refresh":
            items = fetch_all_feeds()
            self.send_json(items)
        elif self.path == "/api/preferences":
            self.send_json(load_json(PREFS_FILE, {}))
        elif self.path == "/api/sources":
            self.send_json(FEEDS)
        else:
            if self.path == "/":
                self.path = "/index.html"
            super().do_GET()

    def do_POST(self):
        content_length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_length)
        try:
            data = json.loads(body) if body else {}
        except json.JSONDecodeError:
            data = {}

        if self.path == "/api/mark-read":
            news_id = data.get("id")
            if news_id:
                read_ids = load_json(READ_FILE, [])
                if news_id not in read_ids:
                    read_ids.append(news_id)
                    save_json(READ_FILE, read_ids)
                # Remove from news list
                news = load_json(NEWS_FILE, [])
                news = [n for n in news if n["id"] != news_id]
                save_json(NEWS_FILE, news)
            self.send_json({"ok": True})

        elif self.path == "/api/thumbs-up":
            news_id = data.get("id")
            self._apply_vote(news_id, "up")
            self.send_json({"ok": True})

        elif self.path == "/api/thumbs-down":
            news_id = data.get("id")
            self._apply_vote(news_id, "down")
            self.send_json({"ok": True})

        else:
            self.send_error(404)

    def _apply_vote(self, news_id, direction):
        """Apply a vote and update preferences, then mark as read."""
        news = load_json(NEWS_FILE, [])
        item = next((n for n in news if n["id"] == news_id), None)
        if not item:
            return

        prefs = load_json(PREFS_FILE, {
            "upvoted_sources": {}, "downvoted_sources": {},
            "upvoted_categories": {}, "downvoted_categories": {},
            "upvoted_narratives": {}, "downvoted_narratives": {}
        })

        src = item.get("source_id", "")
        cat = item.get("category", "")
        nar = item.get("narrative", "")

        if direction == "up":
            prefs.setdefault("upvoted_sources", {})[src] = prefs.get("upvoted_sources", {}).get(src, 0) + 1
            prefs.setdefault("upvoted_categories", {})[cat] = prefs.get("upvoted_categories", {}).get(cat, 0) + 1
            prefs.setdefault("upvoted_narratives", {})[nar] = prefs.get("upvoted_narratives", {}).get(nar, 0) + 1
        else:
            prefs.setdefault("downvoted_sources", {})[src] = prefs.get("downvoted_sources", {}).get(src, 0) + 1
            prefs.setdefault("downvoted_categories", {})[cat] = prefs.get("downvoted_categories", {}).get(cat, 0) + 1
            prefs.setdefault("downvoted_narratives", {})[nar] = prefs.get("downvoted_narratives", {}).get(nar, 0) + 1

        save_json(PREFS_FILE, prefs)

        # Mark as read and remove
        read_ids = load_json(READ_FILE, [])
        if news_id not in read_ids:
            read_ids.append(news_id)
            save_json(READ_FILE, read_ids)
        news = [n for n in news if n["id"] != news_id]
        save_json(NEWS_FILE, news)

    def send_json(self, data):
        response = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", len(response))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(response)

    def log_message(self, format, *args):
        if "/api/" in (args[0] if args else ""):
            return
        super().log_message(format, *args)


if __name__ == "__main__":
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    # Initialize empty files if needed
    if not NEWS_FILE.exists():
        save_json(NEWS_FILE, [])
    if not PREFS_FILE.exists():
        save_json(PREFS_FILE, {
            "upvoted_sources": {}, "downvoted_sources": {},
            "upvoted_categories": {}, "downvoted_categories": {},
            "upvoted_narratives": {}, "downvoted_narratives": {}
        })
    if not READ_FILE.exists():
        save_json(READ_FILE, [])

    print(f"Starting news server on http://localhost:{PORT}")
    print(f"Data directory: {DATA_DIR}")
    print(f"Configured feeds: {', '.join(FEEDS.keys())}")
    print()

    # Fetch on startup
    fetch_all_feeds()

    server = http.server.HTTPServer(("", PORT), NewsHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
        server.shutdown()
