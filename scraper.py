from datetime import datetime, timedelta, timezone
import re
from urllib.parse import urljoin
from bs4 import BeautifulSoup
from icalendar import Calendar, Event
import requests

HEADERS = {
    "User-Agent": (
        "MegaGamingCalendarBot/1.0 (https://github.com; contact@example.com)"
    )
}
CUTOFF_DAYS = 14


def fetch_minecraft_updates():
    events = []
    cutoff_date = datetime.now(timezone.utc).date() - timedelta(
        days=CUTOFF_DAYS
    )
    api_url = urljoin("https://minecraft.wiki", "api.php")
    seen_uids = set()
    date_pattern = re.compile(r"([A-Z][a-z]+\s+\d{1,2},\s+\d{4})")

    # 1. Upcoming drops from Main_Page (catches Deep Freeze on Dec 8, 2026)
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
    main_text = " ".join(
        BeautifulSoup(main_resp.json()["parse"]["text"]["*"], "html.parser")
        .get_text(" ", strip=True)
        .split()
    )

    for m in re.finditer(
        r"([A-Z][A-Za-z0-9\s:'-]+?)\s+is announced for\s+([A-Z][a-z]+\s+\d{1,2},\s+\d{4})",
        main_text,
    ):
        drop_name = m.group(1).strip(" *•-")
        if len(drop_name) > 40:
            words = drop_name.split()
            drop_name = f"{words[-2]} {words[-1]}"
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
                        f"Game: Minecraft (Java & Bedrock)\nDrop: {drop_name}"
                    ),
                })

    # 2. Released Bedrock & Java versions from version history tables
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
                        f"Game: Minecraft: {edition} Edition\nUpdate:"
                        f" {version_label}"
                    ),
                })

    print(f"[Minecraft] Found {len(events)} events.")
    return events


def fetch_fortnite_seasons():
    url = urljoin("https://fortnite.gg", "season-countdown")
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
                current_mode, current_chapter = "LEGO Fortnite", ""
            elif "All seasons" in text:
                if current_mode == "Fortnite BR":
                    current_mode = "Fortnite OG"
                elif current_mode == "LEGO Fortnite":
                    current_mode = "Fortnite Festival"
                current_chapter = ""
        elif el.name == "h3" and text.startswith("Chapter"):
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

            for label, dt in [("Launches", start_dt), ("Ends", end_dt)]:
                if dt >= cutoff_date:
                    uid = f"fn-{mode_slug}-{season_slug}-{label.lower()}-{dt}@megacalendar"
                    if uid not in seen_uids:
                        seen_uids.add(uid)
                        events.append({
                            "uid": uid,
                            "title": f"{current_mode}: {full_season} {label}",
                            "start": dt,
                            "end": dt + timedelta(days=1),
                            "description": (
                                f"Mode: {current_mode}\nSeason:"
                                f" {full_season}\nSource: {url}"
                            ),
                        })

    print(f"[Fortnite] Found {len(events)} events.")
    return events


def build_ics(events, filename="gaming.ics"):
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
        event.add("dtstamp", now)
        event.add("description", item["description"])
        event.add("transp", "TRANSPARENT")
        cal.add_component(event)

    with open(filename, "wb") as f:
        f.write(cal.to_ical())
    print(f"Generated {filename} with {len(seen)} upcoming/recent events.")


if __name__ == "__main__":
    all_events = []
    try:
        all_events.extend(fetch_minecraft_updates())
    except Exception as e:
        print(f"Minecraft fetch failed: {e}")
    try:
        all_events.extend(fetch_fortnite_seasons())
    except Exception as e:
        print(f"Fortnite fetch failed: {e}")
    build_ics(all_events)
