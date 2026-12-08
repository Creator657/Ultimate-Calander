from datetime import datetime, timedelta, timezone
import os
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
CUTOFF = datetime.now(timezone.utc).date() - timedelta(days=14)


def slugify(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def fetch_minecraft(logs):
    events, seen = [], set()
    api = urljoin("https://minecraft.wiki", "api.php")
    date_re = re.compile(r"([A-Z][a-z]+\s+\d{1,2},\s+\d{4})")

    # 1. Game drops from Main_Page Franchise news
    r = requests.get(
        api,
        params={
            "action": "parse",
            "page": "Main_Page",
            "prop": "text",
            "format": "json",
        },
        headers=HEADERS,
        timeout=15,
    )
    r.raise_for_status()
    soup_main = BeautifulSoup(
        r.json()["parse"]["text"]["*"], "html.parser"
    )
    flat_text = " ".join(
        soup_main.get_text(" ", strip=True).replace("\xa0", " ").split()
    )

    drops_found = 0

    # Pattern A: "<Date> <Drop Name> is released..."
    for m in re.finditer(
        r"([A-Z][a-z]+\s+\d{1,2},\s+\d{4})\s+([A-Z][A-Za-z0-9\s:'-]{2,30}?)\s+is released\b",
        flat_text,
    ):
        name = m.group(2).strip(" *•-")
        try:
            dt = datetime.strptime(m.group(1), "%B %d, %Y").date()
            uid = f"mc-drop-{slugify(name)}-{dt}@megacalendar"
            if dt >= CUTOFF and uid not in seen:
                seen.add(uid)
                drops_found += 1
                events.append((
                    uid,
                    f"Minecraft Game Drop: {name}",
                    dt,
                    f"Game: Minecraft (Java & Bedrock)\nDrop: {name}",
                ))
        except ValueError:
            pass

    # Pattern B: "<Drop Name> is announced for <Month DD, YYYY>"
    for m in re.finditer(
        r"([A-Z][A-Za-z0-9\s:'-]{2,30}?)\s+is announced for\s+([A-Z][a-z]+\s+\d{1,2},\s+\d{4})",
        flat_text,
    ):
        name = re.sub(
            r"^[A-Z][a-z]+\s+\d{1,2},\s+\d{4}\s+", "", m.group(1).strip(" *•-")
        )
        try:
            dt = datetime.strptime(m.group(2), "%B %d, %Y").date()
            uid = f"mc-drop-{slugify(name)}-{dt}@megacalendar"
            if dt >= CUTOFF and uid not in seen:
                seen.add(uid)
                drops_found += 1
                events.append((
                    uid,
                    f"Minecraft Game Drop: {name}",
                    dt,
                    f"Game: Minecraft (Java & Bedrock)\nDrop: {name}",
                ))
        except ValueError:
            pass

    logs.append(f"Minecraft Main_Page: OK ({drops_found} drops)")

    # 2. Released & scheduled Bedrock & Java versions
    for ed, pg in [
        ("Bedrock", "Bedrock_Edition_version_history"),
        ("Java", "Java_Edition_version_history"),
    ]:
        res = requests.get(
            api,
            params={
                "action": "parse",
                "page": pg,
                "prop": "text",
                "format": "json",
            },
            headers=HEADERS,
            timeout=15,
        )
        if not res.ok:
            logs.append(f"Minecraft {ed}: HTTP {res.status_code}")
            continue
        soup = BeautifulSoup(res.json()["parse"]["text"]["*"], "html.parser")
        ed_count = 0
        for row in soup.select("table.wikitable tr"):
            cells = [
                c.get_text(" ", strip=True) for c in row.find_all(["th", "td"])
            ]
            if len(cells) < 2:
                continue
            vm = re.match(r"^(\d+\.\d+(?:\.\d+)?(?:\s*\([^)]+\))?)", cells[0])
            dm = date_re.search(" ".join(cells[1:])) if vm else None
            if not dm:
                continue
            try:
                dt = datetime.strptime(dm.group(1), "%B %d, %Y").date()
            except ValueError:
                continue
            ver = vm.group(1).strip()
            uid = f"mc-{ed.lower()}-{slugify(ver)}@megacalendar"
            if dt >= CUTOFF and uid not in seen:
                seen.add(uid)
                ed_count += 1
                events.append((
                    uid,
                    f"Minecraft {ed} {ver} Release",
                    dt,
                    f"Game: Minecraft: {ed} Edition\nUpdate: {ver}",
                ))
        logs.append(f"Minecraft {ed}: OK ({ed_count} releases)")

    return events


def fetch_fortnite(logs):
    events, seen = [], set()
    url = urljoin("https://fortnite.gg", "season-countdown")
    r = requests.get(url, headers=HEADERS, timeout=15)
    if not r.ok:
        logs.append(f"Fortnite.gg: HTTP {r.status_code}")
        return events

    soup = BeautifulSoup(r.text, "html.parser")
    h4_tags = soup.find_all("h4")
    mode, chap, all_seasons_idx = "Fortnite BR", "", 0

    for el in soup.find_all(["h2", "h3", "h4"]):
        t = " ".join(el.get_text(" ", strip=True).split())
        if el.name == "h2":
            if "LEGO" in t:
                mode, chap = "LEGO Fortnite", ""
            elif "All seasons" in t:
                all_seasons_idx += 1
                if all_seasons_idx == 1:
                    mode = "Fortnite BR"
                elif all_seasons_idx == 2:
                    mode = "Fortnite OG"
                else:
                    mode = "Fortnite Festival"
                chap = ""
        elif el.name == "h3" and t.startswith("Chapter"):
            chap = t
        elif el.name == "h4":
            dm = None
            curr = el.parent
            for _ in range(3):
                if not curr:
                    break
                ct = " ".join(curr.get_text(" ", strip=True).split())
                if len(ct) < 250:
                    dm = re.search(
                        r"([A-Z][a-z]{2}\s+\d{1,2}(?:,\s*\d{4})?)\s*[–-]\s*([A-Z][a-z]{2}\s+\d{1,2},\s*\d{4})",
                        ct,
                    )
                    if dm:
                        break
                curr = curr.parent

            if not dm:
                continue

            try:
                end_dt = datetime.strptime(
                    dm.group(2).strip(), "%b %d, %Y"
                ).date()
                s_str = (
                    dm.group(1).strip()
                    if "," in dm.group(1)
                    else f"{dm.group(1).strip()}, {end_dt.year}"
                )
                start_dt = datetime.strptime(s_str, "%b %d, %Y").date()
                if start_dt > end_dt:
                    start_dt = start_dt.replace(year=end_dt.year - 1)
            except ValueError:
                continue

            full = f"{chap} {t}".strip()
            for lbl, dt in [("Launches", start_dt), ("Ends", end_dt)]:
                uid = f"fn-{slugify(mode)}-{slugify(full)}-{lbl.lower()}-{dt}@megacalendar"
                if dt >= CUTOFF and uid not in seen:
                    seen.add(uid)
                    events.append((
                        uid,
                        f"{mode}: {full} {lbl}",
                        dt,
                        f"Mode: {mode}\nSeason: {full}",
                    ))

    logs.append(f"Fortnite.gg: OK ({len(events)} season events from {len(h4_tags)} cards)")
    return events


def update_run_log(now, logs, event_count, filename="run_log.txt"):
    """Prepends the current run log and prunes entries older than 30 days."""
    new_entry = "\n".join([
        f"=== RUN LOG ({now.strftime('%Y-%m-%d %H:%M:%S UTC')}) ===",
        *logs,
        f"Total events generated: {event_count}",
    ])

    kept_entries = [new_entry]
    log_cutoff = now - timedelta(days=30)

    if os.path.exists(filename):
        with open(filename, "r", encoding="utf-8") as f:
            existing_text = f.read().strip()

        for block in existing_text.split("=== RUN LOG ("):
            block = block.strip()
            if not block:
                continue
            full_block = "=== RUN LOG (" + block
            m = re.match(r"=== RUN LOG \((\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) UTC\) ===", full_block)
            if m:
                try:
                    entry_dt = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
                    if entry_dt >= log_cutoff:
                        kept_entries.append(full_block)
                except ValueError:
                    pass

    with open(filename, "w", encoding="utf-8") as f:
        f.write("\n\n".join(kept_entries) + "\n")

    print(new_entry)


def main():
    all_ev, logs = [], []
    now = datetime.now(timezone.utc)

    for name, fn in [("Minecraft", fetch_minecraft), ("Fortnite", fetch_fortnite)]:
        try:
            all_ev.extend(fn(logs))
        except Exception as e:
            logs.append(f"{name} ERROR: {type(e).__name__}: {e}")

    cal = Calendar()
    cal.add("prodid", "-//Mega Gaming Calendar//EN")
    cal.add("version", "2.0")
    cal.add("calscale", "GREGORIAN")
    cal.add("method", "PUBLISH")
    cal.add("x-wr-calname", "Mega Gaming Calendar")
    cal.add("x-wr-caldesc", "Automated Fortnite and Minecraft release schedule")

    for uid, title, dt, desc in sorted(all_ev, key=lambda x: (x[2], x[1])):
        ev = Event()
        ev.add("uid", uid)
        ev.add("summary", title)
        ev.add("dtstart", dt)
        ev.add("dtend", dt + timedelta(days=1))
        ev.add("dtstamp", now)
        ev.add("description", desc)
        ev.add("transp", "TRANSPARENT")
        cal.add_component(ev)

    with open("gaming.ics", "wb") as f:
        f.write(cal.to_ical())

    update_run_log(now, logs, len(all_ev))


if __name__ == "__main__":
    main()
