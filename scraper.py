from datetime import datetime, timedelta, timezone
import os
import re
from urllib.parse import urljoin
from bs4 import BeautifulSoup
from icalendar import Calendar, Event
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

HEADERS = {
    "User-Agent": "MegaGamingCalendarBot/2.2 (https://github.com)"
}
CUTOFF = datetime.now(timezone.utc).date() - timedelta(days=30)

def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")

def get_session() -> requests.Session:
    session = requests.Session()
    retries = Retry(
        total=3,
        backoff_factor=1,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
    )
    session.mount("https://", HTTPAdapter(max_retries=retries))
    session.headers.update(HEADERS)
    return session

def parse_date_safe(date_str: str):
    clean = re.sub(r"(\d+)(st|nd|rd|th)", r"\1", date_str.strip())
    for fmt in ("%B %d, %Y", "%b %d, %Y", "%Y-%m-%d", "%d %B %Y", "%d %b %Y"):
        try:
            return datetime.strptime(clean, fmt).date()
        except ValueError:
            continue
    return None

def fetch_wiki(session: requests.Session, logs: list) -> list:
    ev, seen = [], set()
    api = urljoin("https://minecraft.wiki", "api.php")

    # 1. Minecraft Wiki Main Page (Game Drops)
    try:
        r = session.get(
            api,
            params={"action": "parse", "page": "Main_Page", "prop": "text", "format": "json"},
            timeout=15,
        )
        r.raise_for_status()
        soup = BeautifulSoup(r.json()["parse"]["text"]["*"], "html.parser")
        flat = " ".join(soup.get_text(" ", strip=True).replace("\xa0", " ").split())
        df = 0

        for chunk in re.split(r"(?=[A-Z][a-z]+\s+\d{1,2},\s+\d{4}\b)", flat):
            chunk = chunk[:220]
            m_rel = re.match(
                r"^([A-Z][a-z]+\s+\d{1,2},\s+\d{4})\s+(.+?)\s+is released(?:\s+as\s+([^.]+))?",
                chunk,
            )
            m_ann = re.match(
                r"^([A-Z][a-z]+\s+\d{1,2},\s+\d{4})\s+(.+?)\s+is announced for\s+([A-Z][a-z]+\s+\d{1,2},\s+\d{4})",
                chunk,
            )
            if m_rel:
                dt = parse_date_safe(m_rel.group(1))
                nm = m_rel.group(2).strip(" *•:-")
                extra = f" ({m_rel.group(3).strip()})" if m_rel.group(3) else ""
                if nm and dt and dt >= CUTOFF and len(nm) <= 60:
                    uid = f"mc-drop-{slug(nm)}-{dt}@megacalendar"
                    if uid not in seen:
                        seen.add(uid)
                        df += 1
                        ev.append((uid, f"Minecraft Game Drop: {nm}", dt, f"{nm} released{extra}."))
            elif m_ann:
                nm = m_ann.group(2).strip(" *•:-")
                dt = parse_date_safe(m_ann.group(3))
                if nm and dt and dt >= CUTOFF and len(nm) <= 60:
                    uid = f"mc-drop-{slug(nm)}-{dt}@megacalendar"
                    if uid not in seen:
                        seen.add(uid)
                        df += 1
                        ev.append((uid, f"Minecraft Game Drop: {nm}", dt, f"{nm} scheduled release."))
        logs.append(f"Minecraft Wiki Main_Page: OK ({df} drops)")
    except Exception as e:
        logs.append(f"Minecraft Wiki Main_Page: ERROR ({e})")

    # 2. Minecraft Bedrock Version History Only
    try:
        res = session.get(
            api,
            params={"action": "parse", "page": "Bedrock_Edition_version_history", "prop": "text", "format": "json"},
            timeout=15,
        )
        res.raise_for_status()
        ec = 0
        soup = BeautifulSoup(res.json()["parse"]["text"]["*"], "html.parser")
        for row in soup.select("table.wikitable tr"):
            cells = [c.get_text(" ", strip=True) for c in row.find_all(["th", "td"])]
            if len(cells) < 2:
                continue
            vm = re.search(r"\b(\d+\.\d+(?:\.\d+)?(?:\s*\([^)]+\))?)\b", cells[0])
            dm = re.search(r"([A-Z][a-z]+\s+\d{1,2},\s+\d{4})", " ".join(cells[1:]))
            if not vm or not dm:
                continue
            dt = parse_date_safe(dm.group(1))
            if not dt or dt < CUTOFF:
                continue
            ver = vm.group(1).strip()
            uid = f"mc-bedrock-{slug(ver)}@megacalendar"
            if uid not in seen:
                seen.add(uid)
                ec += 1
                ev.append((uid, f"Minecraft Bedrock {ver} Release", dt, f"Minecraft Bedrock Edition {ver} (Minecraft Wiki)"))
        logs.append(f"Minecraft Wiki Bedrock: OK ({ec} releases)")
    except Exception as e:
        logs.append(f"Minecraft Wiki Bedrock: ERROR ({e})")

    return ev
def fetch_msm(session: requests.Session, logs: list) -> list:
    ev, seen = [], set()

    # 1. Official Big Blue Bubble MSM Updates Blog
    bbb_url = urljoin("https://www.bigbluebubble.com/", "category/games/my-singing-monsters-updates/")
    try:
        r = session.get(bbb_url, timeout=15)
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "html.parser")
        bc = 0
        for art in soup.find_all(["article", "div"]):
            h = art.find(["h2", "h3"])
            if not h:
                continue
            title = " ".join(h.get_text(" ", strip=True).split())
            if not title or len(title) > 80:
                continue
            txt = " ".join(art.get_text(" ", strip=True).split())
            dm = re.search(r"([A-Z][a-z]+\s+\d{1,2},\s+\d{4})", txt)
            if not dm:
                continue
            dt = parse_date_safe(dm.group(1))
            if not dt or dt < CUTOFF:
                continue
            uid = f"msm-bbb-{slug(title)}-{dt}@megacalendar"
            if uid not in seen:
                seen.add(uid)
                bc += 1
                ev.append((uid, f"My Singing Monsters: {title}", dt, f"{title} (Official Big Blue Bubble Update)"))
        logs.append(f"MSM Official Blog: OK ({bc} updates)")
    except Exception as e:
        logs.append(f"MSM Official Blog: ERROR ({e})")

    # 2. MSM Wiki Upcoming Features & Version History (via MediaWiki API)
    msm_api = urljoin("https://mysingingmonsters.fandom.com/", "api.php")
    for pg, label in [("Upcoming_Features", "Upcoming"), ("Version_History", "Patches")]:
        try:
            res = session.get(
                msm_api,
                params={"action": "parse", "page": pg, "prop": "text", "format": "json"},
                timeout=15,
            )
            res.raise_for_status()
            wc = 0
            soup = BeautifulSoup(res.json()["parse"]["text"]["*"], "html.parser")
            year_match = re.search(r"\b(202\d)\b", soup.get_text(" ", strip=True))
            default_year = int(year_match.group(1)) if year_match else datetime.now(timezone.utc).year

            for li in soup.find_all(["li", "tr"]):
                txt = " ".join(li.get_text(" ", strip=True).split())
                if len(txt) < 12 or len(txt) > 250:
                    continue
                dm = re.search(r"([A-Z][a-z]+\s+\d{1,2}(?:st|nd|rd|th)?(?:,\s*\d{4})?)", txt)
                if not dm:
                    continue
                raw_d = dm.group(1)
                if "," not in raw_d:
                    raw_d = f"{raw_d}, {default_year}"
                dt = parse_date_safe(raw_d)
                if not dt or dt < CUTOFF:
                    continue
                summary = re.sub(r"^.*?:\s*", "", txt)[:70].strip(" .:-")
                if len(summary) < 5:
                    continue
                uid = f"msm-wiki-{slug(summary)}-{dt}@megacalendar"
                if uid not in seen:
                    seen.add(uid)
                    wc += 1
                    ev.append((uid, f"MSM: {summary}", dt, txt[:250]))
            logs.append(f"MSM Wiki {label}: OK ({wc} events)")
        except Exception as e:
            logs.append(f"MSM Wiki {label}: ERROR ({e})")

    return ev

def fetch_fortnite(session: requests.Session, logs: list) -> list:
    ev, seen = [], set()
    fn_url = urljoin("https://fortnite.gg", "season-countdown")
    try:
        r = session.get(fn_url, timeout=15)
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "html.parser")
        mode, chap, idx = "Fortnite BR", "", 0

        for el in soup.find_all(["h2", "h3", "h4"]):
            t = " ".join(el.get_text(" ", strip=True).split())
            if el.name == "h2":
                if "LEGO" in t:
                    mode, chap = "LEGO Fortnite", ""
                elif "All seasons" in t:
                    idx += 1
                    mode = "Fortnite BR" if idx == 1 else ("Fortnite OG" if idx == 2 else "Fortnite Festival")
                    chap = ""
            elif el.name == "h3" and t.startswith("Chapter"):
                chap = t
            elif el.name == "h4":
                dm, curr = None, el.parent
                for _ in range(4):
                    if not curr:
                        break
                    ct = " ".join(curr.get_text(" ", strip=True).split())
                    if len(ct) < 400:
                        dm = re.search(
                            r"([A-Z][a-z]{2}\s+\d{1,2}(?:,\s*\d{4})?)\s*[–—-]\s*([A-Z][a-z]{2}\s+\d{1,2},\s*\d{4})",
                            ct,
                        )
                        if dm:
                            break
                    curr = curr.parent
                if not dm:
                    continue

                end_dt = parse_date_safe(dm.group(2))
                if not end_dt:
                    continue

                start_raw = dm.group(1).strip()
                if "," in start_raw:
                    start_dt = parse_date_safe(start_raw)
                else:
                    start_dt = parse_date_safe(f"{start_raw}, {end_dt.year}")
                    if not start_dt:
                        start_dt = parse_date_safe(f"{start_raw}, {end_dt.year - 1}")
                    elif start_dt > end_dt:
                        start_dt = start_dt.replace(year=end_dt.year - 1)

                if not start_dt:
                    continue

                full = f"{chap} {t}".strip()
                for lbl, dt in [("Launches", start_dt), ("Ends", end_dt)]:
                    uid = f"fn-{slug(mode)}-{slug(full)}-{lbl.lower()}-{dt}@megacalendar"
                    if dt >= CUTOFF and uid not in seen:
                        seen.add(uid)
                        ev.append((uid, f"{mode}: {full} {lbl}", dt, f"{mode}: {full} ({lbl})"))
        logs.append(f"Fortnite.gg: OK ({len(ev)} events)")
    except Exception as e:
        logs.append(f"Fortnite.gg: ERROR ({e})")

    return ev

def save_log(now: datetime, logs: list, count: int, fn: str = "run_log.txt"):
    entry = "\n".join([f"=== RUN LOG ({now.strftime('%Y-%m-%d %H:%M:%S UTC')}) ===", *logs, f"Total unique events: {count}"])
    kept, cutoff = [entry], now - timedelta(days=30)
    if os.path.exists(fn):
        with open(fn, encoding="utf-8") as f:
            content = f.read()
        for blk in content.split("=== RUN LOG ("):
            if blk.strip():
                fb = "=== RUN LOG (" + blk.strip()
                m = re.match(r"=== RUN LOG \((\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) UTC\) ===", fb)
                if m and datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc) >= cutoff:
                    kept.append(fb)
    with open(fn, "w", encoding="utf-8") as f:
        f.write("\n\n".join(kept) + "\n")
    print(entry)

def main():
    raw, logs, now = [], [], datetime.now(timezone.utc)
    session = get_session()

    for name, fn in [("Minecraft", fetch_wiki), ("MSM", fetch_msm), ("Fortnite", fetch_fortnite)]:
        try:
            raw.extend(fn(session, logs))
        except Exception as e:
            logs.append(f"{name} CRITICAL ERROR: {e}")

    all_ev = list({i[0]: i for i in raw}.values())

    if not all_ev and os.path.exists("gaming.ics"):
        logs.append("WARNING: 0 events fetched; keeping existing gaming.ics intact.")
        save_log(now, logs, 0)
        return

    cal = Calendar()
    cal.add("prodid", "-//Mega Gaming Calendar//Ultimate-Calander//EN")
    cal.add("version", "2.0")
    cal.add("calscale", "GREGORIAN")
    cal.add("method", "PUBLISH")
    cal.add("x-wr-calname", "Mega Gaming Calendar")
    cal.add("x-wr-caldesc", "Automated Fortnite, Minecraft Bedrock, and My Singing Monsters schedule")

    for uid, title, dt, desc in sorted(all_ev, key=lambda x: (x[2], x[1])):
        ev = Event()
        ev.add("uid", uid)
        ev.add("summary", title)
        ev.add("dtstart", dt, parameters={"value": "DATE"})
        ev.add("dtend", dt + timedelta(days=1), parameters={"value": "DATE"})
        ev.add("dtstamp", datetime(dt.year, dt.month, dt.day, 0, 0, 0, tzinfo=timezone.utc))
        ev.add("status", "CONFIRMED")
        ev.add("sequence", 0)
        ev.add("description", desc)
        ev.add("transp", "TRANSPARENT")
        cal.add_component(ev)

    with open("gaming.ics", "wb") as f:
        f.write(cal.to_ical())

    save_log(now, logs, len(all_ev))

if __name__ == "__main__":
    main()
