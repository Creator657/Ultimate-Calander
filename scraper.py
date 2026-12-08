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
    "User-Agent": "MegaGamingCalendarBot/2.0 (https://github.com)"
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


def fetch_mojang(session: requests.Session, logs: list) -> list:
    ev, seen = [], set()
    piston_url = urljoin("https://mojang.com", "mc/game/version_manifest_v2.json")
    news_url = urljoin("https://mojang.com", "news.json")

    try:
        r = session.get(piston_url, timeout=15)
        r.raise_for_status()
        jc = 0
        for v in r.json().get("versions", []):
            if v.get("type") != "release":
                continue
            ver = v.get("id", "").strip()
            try:
                dt = datetime.fromisoformat(v["releaseTime"].replace("Z", "+00:00")).date()
            except Exception:
                continue
            if dt < CUTOFF:
                break
            uid = f"mc-java-{slug(ver)}@megacalendar"
            if uid not in seen:
                seen.add(uid)
                jc += 1
                ev.append((uid, f"Minecraft Java {ver} Release", dt, f"Minecraft Java Edition {ver} official release."))
        logs.append(f"Mojang Piston Meta (Java): OK ({jc} releases)")
    except Exception as e:
        logs.append(f"Mojang Piston Meta (Java): ERROR ({e})")

    try:
        nr = session.get(news_url, timeout=15)
        nr.raise_for_status()
        nc = 0
        for entry in nr.json().get("entries", []):
            title = entry.get("title", "").strip()
            text = entry.get("text", "").strip()
            combined = f"{title} {text}"
            if not re.search(r"\b(game drop|deep freeze|is out now|available now|update|java edition|bedrock edition|\d+\.\d+)\b", combined, re.I):
                continue
            if re.search(r"\b(marketplace|realms|merch|sale|cape|wallpaper|sweepstakes)\b", title, re.I):
                continue
            dt = parse_date_safe(entry.get("date", "")[:10])
            if not dt or dt < CUTOFF:
                continue
            uid = f"mc-news-{slug(title)}-{dt}@megacalendar"
            if uid not in seen:
                seen.add(uid)
                nc += 1
                ev.append((uid, f"Minecraft Update: {title}", dt, f"{title}: {text[:250]}"))
        logs.append(f"Mojang Launcher News: OK ({nc} updates)")
    except Exception as e:
        logs.append(f"Mojang Launcher News: ERROR ({e})")

    return ev


def fetch_wiki(session: requests.Session, logs: list) -> list:
    ev, seen = [], set()
    api = urljoin("https://minecraft.wiki", "api.php")

    try:
        r = session.get(
            api,
            params={"action": "parse", "page": "Main_Page", "prop": "text", "format": "json"},
            timeout=15,
        )
        r.raise_for_status()
        soup = BeautifulSoup(r.json()["parse"]["text"]["*"], "html.parser")
        df = 0

        for block in soup.find_all(["p", "li", "div"]):
            txt = " ".join(block.get_text(" ", strip=True).replace("\xa0", " ").split())
            if len(txt) > 300:
                continue
            m_rel = re.search(r"([A-Z][a-z]+\s+\d{1,2},\s+\d{4})\s+(.+?)\s+is released\b", txt)
            m_ann = re.search(r"^(.+?)\s+is announced for\s+([A-Z][a-z]+\s+\d{1,2},\s+\d{4})", txt)

            nm, dt = None, None
            if m_rel:
                dt = parse_date_safe(m_rel.group(1))
                nm = m_rel.group(2).strip(" *•:-")
            elif m_ann:
                nm = m_ann.group(1).strip(" *•:-")
                dt = parse_date_safe(m_ann.group(2))

            if nm and dt and dt >= CUTOFF and len(nm) <= 50:
                uid = f"mc-drop-{slug(nm)}-{dt}@megacalendar"
                if uid not in seen:
                    seen.add(uid)
                    df += 1
                    ev.append((uid, f"Minecraft Game Drop: {nm}", dt, f"{txt}"))
        logs.append(f"Minecraft Wiki Main_Page: OK ({df} drops)")
    except Exception as e:
        logs.append(f"Minecraft Wiki Main_Page: ERROR ({e})")
    for ed, pg in [("Bedrock", "Bedrock_Edition_version_history"), ("Java", "Java_Edition_version_history")]:
        try:
            res = session.get(
                api,
                params={"action": "parse", "page": pg, "prop": "text", "format": "json"},
                timeout=15,
            )
            res.raise_for_status()
            ec = 0
            soup = BeautifulSoup(res.json()["parse"]["text"]["*"], "html.parser")
            for row in soup.select("table.wikitable tr"):
                cells = [c.get_text(" ", strip=True) for c in row.find_all(["th", "td"])]
                if len(cells) < 2:
                    continue
                vm = re.match(r"^(\d+\.\d+(?:\.\d+)?(?:\s*\([^)]+\))?)", cells[0])
                if not vm:
                    continue
                dm = re.search(r"([A-Z][a-z]+\s+\d{1,2},\s+\d{4})", " ".join(cells[1:]))
                if not dm:
                    continue
                dt = parse_date_safe(dm.group(1))
                if not dt or dt < CUTOFF:
                    continue
                ver = vm.group(1).strip()
                uid = f"mc-{ed.lower()}-{slug(ver)}@megacalendar"
                if uid not in seen:
                    seen.add(uid)
                    ec += 1
                    ev.append((uid, f"Minecraft {ed} {ver} Release", dt, f"Minecraft {ed} Edition {ver} (Minecraft Wiki)"))
            logs.append(f"Minecraft Wiki {ed}: OK ({ec} releases)")
        except Exception as e:
            logs.append(f"Minecraft Wiki {ed}: ERROR ({e})")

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

    for name, fn in [("Mojang", fetch_mojang), ("Wiki", fetch_wiki), ("Fortnite", fetch_fortnite)]:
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
    cal.add("x-wr-caldesc", "Automated Fortnite and Minecraft release schedule")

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
