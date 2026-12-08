from datetime import datetime, timedelta, timezone
import re
from bs4 import BeautifulSoup
from icalendar import Calendar, Event
import requests

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (compatible; MegaGamingCalendarBot/1.0;"
        " +https://github.com)"
    )
}

CUTOFF_DAYS = 14


def fetch_minecraft_updates():
    """Fetches recent Bedrock releases AND upcoming drops from Minecraft Wiki's API."""
    events = []
    cutoff_date = datetime.now(timezone.utc).date() - timedelta(
        days=CUTOFF_DAYS
    )
    api_url = "https://minecraft.wiki"
    seen_versions = set()
    date_pattern = re.compile(r"([A-Z][a-z]+\s+\d{1,2},\s+\d{4})")

    # 1. Fetch released Bedrock versions from Bedrock_Edition_version_history
    resp = requests.get(
        api_url,
        params={
            "action": "parse",
            "page": "Bedrock_Edition_version_history",
            "prop": "text",
            "format": "json",
        },
        headers=HEADERS,
        timeout=15,
    )
    resp.raise_for_status()
    soup = BeautifulSoup(resp.json()["parse"]["text"]["*"], "html.parser")

    for row in soup.select("table.wikitable tr"):
        cells = [c.get_text(" ", strip=True) for c in row.find_all(["th", "td"])]
        if len(cells) < 3:
            continue

        ver_match = re.match(
            r"^(\d+\.\d+(?:\.\d+)?(?:\s*\([^)]+\))?)", cells[0]
        )
        if not ver_match:
            continue

        version_label = ver_match.group(1).strip()
        if version_label in seen_versions:
            continue

        date_match = date_pattern.search(" ".join(cells[2:]))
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

        seen_versions.add(version_label)
        slug = re.sub(r"[^a-z0-9]+", "-", version_label.lower()).strip("-")
        events.append({
            "uid": f"mc-bedrock-{slug}@megacalendar",
            "title": f"Minecraft Bedrock {version_label} Release",
            "start": release_dt,
            "end": release_dt + timedelta(days=1),
            "description": (
                "Game: Minecraft: Bedrock Edition\n"
                f"Update: {version_label}\n"
                "Source: https://minecraft.wiki/w/Bedrock_Edition_version_history"
            ),
        })

    # 2. Fetch upcoming scheduled drops from Planned_versions (catches tomorrow's Deep Freeze drop)
    planned_resp = requests.get(
        api_url,
        params={
            "action": "parse",
            "page": "Planned_versions",
            "prop": "text",
            "format": "json",
        },
        headers=HEADERS,
        timeout=15,
    )
    if planned_resp.ok:
        p_soup = BeautifulSoup(
            planned_resp.json()["parse"]["text"]["*"], "html.parser"
        )
        for row in p_soup.select("table.wikitable tr"):
            row_text = " ".join(row.get_text(" ", strip=True).split())
            date_match = date_pattern.search(row_text)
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

            cells = [
                c.get_text(" ", strip=True) for c in row.find_all(["th", "td"])
            ]
            label = cells[0] if cells else "Upcoming Update"
            slug = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")
            uid = f"mc-planned-{slug}-{release_dt}@megacalendar"

            if uid not in seen_versions:
                seen_versions.add(uid)
                events.append({
                    "uid": uid,
                    "title": f"Minecraft Upcoming Update: {label}",
                    "start": release_dt,
                    "end": release_dt + timedelta(days=1),
                    "description": (
                        f"Details: {row_text}\n"
                        "Source: https://minecraft.wiki"
                    ),
                })

    return events


def fetch_fortnite_seasons():
    """Scrapes active and upcoming Fortnite seasons from fortnite.gg/season-countdown."""
    url = "https://fortnite.gg/season-countdown"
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
