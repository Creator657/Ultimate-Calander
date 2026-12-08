from datetime import datetime, timedelta, timezone
import os
import re
from urllib.parse import urljoin
from bs4 import BeautifulSoup
from icalendar import Calendar, Event
import requests

H = {"User-Agent": "MegaGamingCalendarBot/1.0 (https://github.com)"}
CUTOFF = datetime.now(timezone.utc).date() - timedelta(days=14)
slug = lambda s: re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def fetch_mojang(logs):
    ev, seen = [], set()
    # 1. Mojang Piston Meta (Java releases)
    r = requests.get(
        urljoin("https://mojang.com", "mc/game/version_manifest_v2.json"),
        headers=H,
        timeout=15,
    )
    if r.ok:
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
                ev.append((uid, f"Minecraft Java {ver} Release", dt, f"Minecraft Java {ver} (Mojang API)"))
        logs.append(f"Mojang Piston Meta (Java): OK ({jc} releases)")
    else:
        logs.append(f"Mojang Piston Meta (Java): HTTP {r.status_code}")

    # 2. Mojang Launcher News JSON (Drops & updates)
    nr = requests.get(urljoin("https://mojang.com", "news.json"), headers=H, timeout=15)
    if nr.ok:
        nc = 0
        for e in nr.json().get("entries", []):
            t, txt = e.get("title", "").strip(), e.get("text", "").strip()
            if not re.search(r"\b(game drop|deep freeze|is out now|available now|update|26\.|27\.)\b", f"{t} {txt}", re.I):
                continue
            if re.search(r"\b(marketplace|realms|merch|sale|cape)\b", t, re.I):
                continue
            try:
                dt = datetime.strptime(e.get("date", "")[:10], "%Y-%m-%d").date()
            except Exception:
                continue
            uid = f"mc-news-{slug(t)}-{dt}@megacalendar"
            if dt >= CUTOFF and uid not in seen:
                seen.add(uid)
                nc += 1
                ev.append((uid, f"Minecraft News: {t}", dt, f"{t}: {txt[:200]}"))
        logs.append(f"Mojang Official News: OK ({nc} updates)")
    else:
        logs.append(f"Mojang Official News: HTTP {nr.status_code}")
    return ev


def fetch_wiki(logs):
    ev, seen = [], set()
    api = urljoin("https://minecraft.wiki", "api.php")
    r = requests.get(api, params={"action": "parse", "page": "Main_Page", "prop": "text", "format": "json"}, headers=H, timeout=15)
    r.raise_for_status()
    flat = " ".join(BeautifulSoup(r.json()["parse"]["text"]["*"], "html.parser").get_text(" ", strip=True).replace("\xa0", " ").split())
    df = 0
    for pat, gn, gd in [
        (r"([A-Z][a-z]+\s+\d{1,2},\s+\d{4})\s+([A-Z][A-Za-z0-9\s:'-]{2,30}?)\s+is released\b", 2, 1),
        (r"([A-Z][A-Za-z0-9\s:'-]{2,30}?)\s+is announced for\s+([A-Z][a-z]+\s+\d{1,2},\s+\d{4})", 1, 2),
    ]:
        for m in re.finditer(pat, flat):
            nm = re.sub(r"^[A-Z][a-z]+\s+\d{1,2},\s+\d{4}\s+", "", m.group(gn).strip(" *•-"))
            try:
                dt = datetime.strptime(m.group(gd), "%B %d, %Y").date()
            except ValueError:
                continue
            uid = f"mc-drop-{slug(nm)}-{dt}@megacalendar"
            if dt >= CUTOFF and uid not in seen:
                seen.add(uid)
                df += 1
                ev.append((uid, f"Minecraft Game Drop: {nm}", dt, f"Drop: {nm} (Minecraft Wiki)"))
    logs.append(f"Minecraft Wiki Main_Page: OK ({df} drops)")

    for ed, pg in [("Bedrock", "Bedrock_Edition_version_history"), ("Java", "Java_Edition_version_history")]:
        res = requests.get(api, params={"action": "parse", "page": pg, "prop": "text", "format": "json"}, headers=H, timeout=15)
        if not res.ok:
            logs.append(f"Minecraft Wiki {ed}: HTTP {res.status_code}")
            continue
        ec = 0
        for row in BeautifulSoup(res.json()["parse"]["text"]["*"], "html.parser").select("table.wikitable tr"):
            cells = [c.get_text(" ", strip=True) for c in row.find_all(["th", "td"])]
            vm = re.match(r"^(\d+\.\d+(?:\.\d+)?(?:\s*\([^)]+\))?)", cells[0]) if len(cells) >= 2 else None
            dm = re.search(r"([A-Z][a-z]+\s+\d{1,2},\s+\d{4})", " ".join(cells[1:])) if vm else None
            if not dm:
                continue
            try:
                dt = datetime.strptime(dm.group(1), "%B %d, %Y").date()
            except ValueError:
                continue
            ver = vm.group(1).strip()
            uid = f"mc-{ed.lower()}-{slug(ver)}@megacalendar"
            if dt >= CUTOFF and uid not in seen:
                seen.add(uid)
                ec += 1
                ev.append((uid, f"Minecraft {ed} {ver} Release", dt, f"Minecraft {ed} {ver}"))
        logs.append(f"Minecraft Wiki {ed}: OK ({ec} releases)")
    return ev


def fetch_fortnite(logs):
    ev, seen = [], set()
    r = requests.get(urljoin("https://fortnite.gg", "season-countdown"), headers=H, timeout=15)
    if not r.ok:
        logs.append(f"Fortnite.gg: HTTP {r.status_code}")
        return ev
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
            for _ in range(3):
                if not curr:
                    break
                ct = " ".join(curr.get_text(" ", strip=True).split())
                if len(ct) < 250:
                    dm = re.search(r"([A-Z][a-z]{2}\s+\d{1,2}(?:,\s*\d{4})?)\s*[–-]\s*([A-Z][a-z]{2}\s+\d{1,2},\s*\d{4})", ct)
                    if dm:
                        break
                curr = curr.parent
            if not dm:
                continue
            try:
                ed = datetime.strptime(dm.group(2).strip(), "%b %d, %Y").date()
                sd = datetime.strptime(dm.group(1).strip() if "," in dm.group(1) else f"{dm.group(1).strip()}, {ed.year}", "%b %d, %Y").date()
                if sd > ed:
                    sd = sd.replace(year=ed.year - 1)
            except ValueError:
                continue
            full = f"{chap} {t}".strip()
            for lbl, dt in [("Launches", sd), ("Ends", ed)]:
                uid = f"fn-{slug(mode)}-{slug(full)}-{lbl.lower()}-{dt}@megacalendar"
                if dt >= CUTOFF and uid not in seen:
                    seen.add(uid)
                    ev.append((uid, f"{mode}: {full} {lbl}", dt, f"{mode}: {full}"))
    logs.append(f"Fortnite.gg: OK ({len(ev)} events)")
    return ev


def save_log(now, logs, count, fn="run_log.txt"):
    entry = "\n".join([f"=== RUN LOG ({now.strftime('%Y-%m-%d %H:%M:%S UTC')}) ===", *logs, f"Total unique events: {count}"])
    kept, cutoff = [entry], now - timedelta(days=30)
    if os.path.exists(fn):
        for blk in open(fn, encoding="utf-8").read().split("=== RUN LOG ("):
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
    for name, fn in [("Mojang", fetch_mojang), ("Wiki", fetch_wiki), ("Fortnite", fetch_fortnite)]:
        try:
            raw.extend(fn(logs))
        except Exception as e:
            logs.append(f"{name} ERROR: {e}")
    all_ev = list({i[0]: i for i in raw}.values())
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
    save_log(now, logs, len(all_ev))


if __name__ == "__main__":
    main()
