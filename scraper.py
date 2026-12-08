from datetime import datetime, timedelta, timezone
import re
from bs4 import BeautifulSoup
from icalendar import Calendar, Event
import requests

HEADERS = {
    "User-Agent": (
        "MegaGamingCalendarBot/1.0"
        " (https://github.com; contact@example.com)"
    )
}

CUTOFF_DAYS = 14


def fetch_minecraft_updates():
    """Fetches recent releases AND upcoming game drops from Minecraft Wiki's MediaWiki API."""
    events = []
    now_utc = datetime.now(timezone.utc)
    cutoff_date = now_utc.date() - timedelta(days=CUTOFF_DAYS)
    api_url = "https://minecraft.wiki"
    seen_uids = set()
    date_pattern = re.compile(r"([A-Z][a-z]+\s+\d{1,2},\s+\d{4})")

    # 1. Fetch upcoming game drops directly from Minecraft Wiki's Main_Page (catches Deep Freeze on Dec 8)
    main_resp = requests.get(
        api_url,
        params={
            "action": "parse",
            "page": "Main_Page",
            "prop": "text",
            "format": "json",
        },
        headers=HEADERS,
        timeout=15,
    )
    main_resp.raise_for_status()
    main_soup = BeautifulSoup(
        main_resp.json()["parse"]["text"]["*"], "html.parser"
    )

    main_text = " ".join(main_soup.get_text(" ", strip=True).split())
    # Matches patterns like: "Deep Freeze Upcoming Dec 8" or "Deep Freeze is announced for December 8, 2026"
    announced_matches = re.finditer(
        r"([A-Z][A-Za-z0-9\s:'-]+?)\s+is announced for\s+([A-Z][a-z]+\s+\d{1,2},\s+\d{4})",
        main_text,
    )
    for m in announced_matches:
        drop_name = m.group(1).strip(" *•-")
        # Keep only the short title after the previous date if concatenated
        if len(drop_name) > 40:
            drop_name = drop_name.split()[-2] + " " + drop_name.split()[-1]
        try:
            release_dt = datetime.strptime(m.group(2), "%B %d, %Y").date()
        except ValueError:
            continue

        if release_dt >= cutoff_date:
            slug = re.sub(r"[^a-z0-9]+", "-", drop_name.lower()).strip("-")
            uid = f"mc-drop-{slug}-{release_dt}@megacalendar"
            if uid not in seen_uids:
                seen_uids.add(uid)
                events.append({
                    "uid": uid,
                    "title": f"Minecraft Game Drop: {drop_name}",
                    "start": release_dt,
                    "end": release_dt + timedelta(days=1),
                    "description": (
                        f"Game: Minecraft (Java & Bedrock)\nDrop: {drop_name}\n"
                        "Source: https://minecraft.wiki"
                    ),
                })

    # 2. Fetch released Bedrock & Java versions from version history tables
    for edition, page_name in [
        ("Bedrock", "Bedrock_Edition_version_history"),
        ("Java", "Java_Edition_version_history"),
    ]:
        resp = requests.get(
            api_url,
            params={
                "action": "parse",
                "page": page_name,
                "prop": "text",
                "format": "json",
            },
            headers=HEADERS,
            timeout=15,
        )
        if not resp.ok:
            continue

        soup = BeautifulSoup(resp.json()["parse"]["text"]["*"], "html.parser")
        for row in soup.select("table.wikitable tr"):
            cells = [
                c.get_text(" ", strip=True) for c in row.find_all(["th", "td"])
            ]
            if len(cells) < 2:
                continue

            ver_match = re.match(
                r"^(\d+\.\d+(?:\.\d+)?(?:\s*\([^)]+\))?)", cells[0]
            )
            if not ver_match:
                continue

            version_label = ver_match.group(1).strip()
            date_match = date_pattern.search(" ".join(cells[1:]))
            if not date_match:
                continue

            try:
                release_dt = datetime.strptime(
                    date_match.group(1), "%B %d, %Y"
                ).date()
            except ValueError:
                continue

            if release_dt < cutoff_date:
                continue

            slug = re.sub(r"[^a-z0-9]+", "-", version_label.lower()).strip("-")
            uid = f"mc-{edition.lower()}-{slug}@megacalendar"
            if uid not in seen_uids:
                seen_uids.add(uid)
                events.append({
                    "uid": uid,
                    "title": f"Minecraft {edition} {version_label} Release",
                    "start": release_dt,
                    "end": release_dt + timedelta(days=1),
                    "description": (
                        f"Game: Minecraft: {edition} Edition\n"
                        f"Update: {version_label}\n"
                        f"Source: https://minecraft.wiki{page_name}"
                    ),
                })

    print(f"[Minecraft] Found {len(events)} events.")
    return events


def fetch_fortnite_seasons():
    """Scrapes active and upcoming Fortnite seasons from fortnite.gg/season-countdown."""
    url = "https://fortnite.gg"
    resp = requests.get(url, headers=HEADERS, timeout=15)
    resp.raise_for_status()

    soup = BeautifulSoup(resp.text, "html.parser")
    cutoff_date = datetime.now(timezone.utc).date() - timedelta(
        days=CUTOFF_DAYS
    )

    events = []
    seen_uids = set()
    current_mode = "Fortnite BR"
    current_chapter = ""

    for el in soup.find_all(["h2", "h3", "h4"]):
        text = " ".join(el.get_text(" ", strip=True).split())

        if el.name == "h2":
            if "LEGO" in text:
                current_mode = "LEGO Fortnite"
                current_chapter = ""
            elif "All seasons" in text:
                if current_mode == "Fortnite BR":
                    current_mode = "Fortnite OG"
                elif current_mode == "LEGO Fortnite":
                    current_mode = "Fortnite Festival"
                current_chapter = ""
        elif el.name == "h3":
            if text.startswith("Chapter"):
                current_chapter = text
        elif el.name == "h4":
            season_name = text
            parent = el.parent
            if not parent:
                continue

            card_text = " ".join(parent.get_text(" ", strip=True).split())
            date_match = re.search(
                r"([A-Z][a-z]{2}\s+\d{1,2}(?:,\s*\d{4})?)\s*[–-]\s*([A-Z][a-z]{2}\s+\d{1,2},\s*\d{4})",
                card_text,
            )
            if not date_match:
                continue

            start_str, end_str = date_match.groups()
            try:
                end_dt = datetime.strptime(end_str.strip(), "%b %d, %Y").date()
                if "," not in start_str:
                    start_str = f"{start_str.strip()}, {end_dt.year}"
                start_dt = datetime.strptime(
                    start_str.strip(), "%b %d, %Y"
                ).date()

                if start_dt > end_dt:
                    start_dt = start_dt.replace(year=end_dt.year - 1)
            except ValueError:
                continue

            full_season = (
                f"{current_chapter} {season_name}".strip()
                if current_chapter
                else season_name
            )
            mode_slug = re.sub(r"[^a-z0-9]+", "-", current_mode.lower()).strip(
                "-"
            )
            season_slug = re.sub(
                r"[^a-z0-9]+", "-", full_season.lower()
            ).strip("-")

            if start_dt >= cutoff_date:
                start_uid = f"fn-{mode_slug}-{season_slug}-start-{start_dt}@megacalendar"
                if start_uid not in seen_uids:
                    seen_uids.add(start_uid)
                    events.append({
                        "uid": start_uid,
                        "title": f"{current_mode}: {full_season} Launches",
                        "start": start_dt,
                        "end": start_dt + timedelta(days=1),
                        "description": (
                            f"Mode: {current_mode}\n"
                            f"Season: {full_season}\n"
                            f"Scheduled End: {end_dt.strftime('%b %d, %Y')}\n"
                            f"Source: {url}"
                        ),
                    })

            if end_dt >= cutoff_date:
                end_uid = (
                    f"fn-{mode_slug}-{season_slug}-end-{end_dt}@megacalendar"
                )
                if end_uid not in seen_uids:
                    seen_uids.add(end_uid)
                    events.append({
                        "uid": end_uid,
                        "title": f"{current_mode}: {full_season} Ends",
                        "start": end_dt,
                        "end": end_dt + timedelta(days=1),
                        "description": (
                            f"Mode: {current_mode}\n"
                            f"Season: {full_season}\n"
                            f"Started: {start_dt.strftime('%b %d, %Y')}\n"
                            f"Source: {url}"
                        ),
                    })

    print(f"[Fortnite] Found {len(events)} events.")
    return events


def build_ics(events, filename="gaming.ics"):
    """Generates a clean, RFC-5545 compliant .ics calendar file."""
    cal = Calendar()
    cal.add("prodid", "-//Mega Gaming Calendar//EN")
    cal.add("version", "2.0")
    cal.add("calscale", "GREGORIAN")
    cal.add("method", "PUBLISH")
    cal.add("x-wr-calname", "Mega Gaming Calendar")
    cal.add("x-wr-caldesc", "Automated Fortnite and Minecraft release schedule")

    now = datetime.now(timezone.utc)
    seen = set()
    events.sort(key=lambda e: (e["start"], e["title"]))

    for item in events:
        if item["uid"] in seen:
            continue
        seen.add(item["uid"])

        event = Event()
        event.add("uid", item["uid"])
        event.add("summary", item["title"])
        event.add("dtstart", item["start"])
        event.add("dtend", item["end"])
