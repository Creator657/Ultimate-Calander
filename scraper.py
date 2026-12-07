import re
from datetime import datetime, timedelta, timezone
import requests
from bs4 import BeautifulSoup
from icalendar import Calendar, Event

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; MegaGamingCalendarBot/1.0; +https://github.com)"
}

# All websites & mode endpoints the scraper checks
SOURCES = {
    "mc_bedrock": "https://minecraft.wiki",
    "fn_br": ("Battle Royale / Infinite", "https://fortnite.gg/season-countdown"),
    "fn_og": ("Fortnite OG", "https://fortnite.gg"),
    "fn_festival": ("Fortnite Festival", "https://fortnite.gg"),
    "fn_lego": ("LEGO Fortnite", "https://fortnite.gg"),
    "fn_fortzone": "https://www.fortzone.gg/countdown",
    "fn_wiki_api": "https://fandom.com",
}

def fetch_minecraft_bedrock():
    """Fetches Minecraft Bedrock Edition releases & game drops from Minecraft Wiki."""
    events = []
    params = {
        "action": "parse",
        "page": "Bedrock_Edition_version_history",
        "prop": "text",
        "format": "json"
    }
    resp = requests.get(SOURCES["mc_bedrock"], params=params, headers=HEADERS, timeout=15)
    resp.raise_for_status()
    html = resp.json()["parse"]["text"]["*"]
    soup = BeautifulSoup(html, "html.parser")

    seen_versions = set()
    date_pattern = re.compile(r"([A-Z][a-z]+\s+\d{1,2},\s+\d{4})")

    for row in soup.select("table.wikitable tr"):
        cells = [c.get_text(" ", strip=True) for c in row.find_all(["th", "td"])]
        if len(cells) < 3:
            continue

        ver_match = re.match(r"^(\d+\.\d+(?:\.\d+)?(?:\s*\([^)]+\))?)", cells[0])
        if not ver_match:
            continue

        version_label = ver_match.group(1).strip()
        if version_label in seen_versions:
            continue

        date_match = date_pattern.search(" ".join(cells[2:]))
        if not date_match:
            continue

        try:
            release_dt = datetime.strptime(date_match.group(1), "%B %d, %Y").date()
        except ValueError:
            continue

        seen_versions.add(version_label)
        slug = re.sub(r"[^a-z0-9]+", "-", version_label.lower()).strip("-")

        events.append({
            "uid": f"mc-bedrock-{slug}@megacalendar",
            "title": f"Minecraft Bedrock {version_label}",
            "start": release_dt,
            "end": release_dt + timedelta(days=1),
            "description": f"Minecraft: Bedrock Edition {version_label} release.\nSource: minecraft.wiki"
        })

        if len(seen_versions) >= 20:
            break

    return events

def parse_fngg_mode_page(mode_label, url):
    """Scrapes season/pass start and end dates from a fortnite.gg mode countdown page."""
    events = []
    resp = requests.get(url, headers=HEADERS, timeout=15)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    text = soup.get_text("\n")

    # Matches season/pass ranges like: "Season 1 Dec 5, 2026 – Mar 3, 2027" or "Season 16 Aug 20 – Nov 1, 2026"
    range_pattern = re.compile(
        r"((?:Season|Pass|Chapter)\s+[A-Za-z0-9:\s-]+?)\s+([A-Z][a-z]{2}\s+\d{1,2}(?:,\s*\d{4})?)\s*[–-]\s*([A-Z][a-z]{2}\s+\d{1,2},\s*\d{4})"
    )

    seen_uids = set()
    for match in range_pattern.finditer(text):
        season_name, start_str, end_str = match.groups()
        season_name = " ".join(season_name.split())
        if len(season_name) > 40:
            continue

        try:
            end_dt = datetime.strptime(end_str.strip(), "%b %d, %Y").date()
            if "," not in start_str:
                start_str = f"{start_str.strip()}, {end_dt.year}"
            start_dt = datetime.strptime(start_str.strip(), "%b %d, %Y").date()
        except ValueError:
            continue

        mode_slug = re.sub(r"[^a-z0-9]+", "-", mode_label.lower()).strip("-")
        season_slug = re.sub(r"[^a-z0-9]+", "-", season_name.lower()).strip("-")

        start_uid = f"fn-{mode_slug}-{season_slug}-start-{start_dt}@megacalendar"
        end_uid = f"fn-{mode_slug}-{season_slug}-end-{end_dt}@megacalendar"

        if start_uid not in seen_uids:
            seen_uids.add(start_uid)
            events.append({
                "uid": start_uid,
                "title": f"[{mode_label}] {season_name} Starts",
                "start": start_dt,
                "end": start_dt + timedelta(days=1),
                "description": f"{mode_label} - {season_name} launch date.\nSource: {url}"
            })

        if end_uid not in seen_uids:
            seen_uids.add(end_uid)
            events.append({
                "uid": end_uid,
                "title": f"[{mode_label}] {season_name} Ends",
                "start": end_dt,
                "end": end_dt + timedelta(days=1),
                "description": f"{mode_label} - {season_name} scheduled end date.\nSource: {url}"
            })

    return events

def fetch_all_fortnite_modes():
    """Fetches dates across Battle Royale/Infinite, OG, Festival, LEGO, and Reload."""
    all_fn_events = []

    # 1. Scrape dedicated fortnite.gg countdown pages for each core mode
    for key in ["fn_br", "fn_og", "fn_festival", "fn_lego"]:
        mode_label, url = SOURCES[key]
        try:
            all_fn_events.extend(parse_fngg_mode_page(mode_label, url))
        except Exception as e:
            print(f"Warning: {mode_label} fetch failed on {url}: {e}")

    # 2. Check Fortnite Wiki API for Reload & Battle Royale season history tables
    try:
        params = {
            "action": "parse",
            "page": "Seasons",
            "prop": "text",
            "format": "json"
        }
        resp = requests.get(SOURCES["fn_wiki_api"], params=params, headers=HEADERS, timeout=15)
        if resp.status_code == 200:
            html = resp.json()["parse"]["text"]["*"]
            soup = BeautifulSoup(html, "html.parser")
            date_pair = re.compile(
                r"([A-Z][a-z]+\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4})\s*[—–-]\s*([A-Z][a-z]+\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4})"
            )
            for row in soup.select("table.wikitable tr")[-8:]:
                cells = [c.get_text(" ", strip=True) for c in row.find_all(["th", "td"])]
                if len(cells) < 3:
                    continue
                row_text = " ".join(cells)
                m = date_pair.search(row_text)
                if m:
                    clean_end = re.sub(r"(\d+)(?:st|nd|rd|th)", r"\1", m.group(2)).replace(",", "")
                    try:
                        end_dt = datetime.strptime(clean_end.strip(), "%B %d %Y").date()
                        season_title = cells[0][:35]
                        slug = re.sub(r"[^a-z0-9]+", "-", season_title.lower()).strip("-")
                        all_fn_events.append({
                            "uid": f"fn-wiki-{slug}-end-{end_dt}@megacalendar",
                            "title": f"[Fortnite Wiki] {season_title} Ends",
                            "start": end_dt,
                            "end": end_dt + timedelta(days=1),
                            "description": f"Verified via Fortnite Wiki.\nSource: https://fortnite.fandom.com/wiki/Seasons"
                        })
                    except ValueError:
                        pass
    except Exception as e:
        print(f"Warning: Fortnite Wiki API fallback failed: {e}")

    return all_fn_events

def build_ics(events, filename="gaming.ics"):
    """Generates the .ics calendar file."""
    cal = Calendar()
    cal.add("prodid", "-//Mega Gaming Calendar//EN")
    cal.add("version", "2.0")
    cal.add("x-wr-calname", "Mega Gaming Calendar")

    now = datetime.now(timezone.utc)
    seen = set()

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
        cal.add_component(event)

    with open(filename, "wb") as f:
        f.write(cal.to_ical())

if __name__ == "__main__":
    all_events = []

    try:
        all_events.extend(fetch_minecraft_bedrock())
    except Exception as e:
        print(f"Minecraft Bedrock error: {e}")

    all_events.extend(fetch_all_fortnite_modes())

    build_ics(all_events)
    print(f"Saved {len(all_events)} total events to gaming.ics")
