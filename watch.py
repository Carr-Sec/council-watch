#!/usr/bin/env python3
"""
Council Watch: get an alert when your city council or county puts surveillance tech
(license plate readers, facial recognition, drones, gunshot sensors...) on a meeting agenda.

Runs daily as a GitHub Action in your own fork. Each new match becomes a GitHub Issue,
so you get an email from GitHub with the meeting, the agenda item and a link.

MIT License, Carr-Sec. https://github.com/Carr-Sec/council-watch
"""
import argparse, datetime as dt, hashlib, io, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request
from html.parser import HTMLParser

try:
    import yaml
except ImportError:  # pragma: no cover
    sys.exit("Missing dependency: pip install -r requirements.txt")

ROOT = os.path.dirname(os.path.abspath(__file__))
LEGISTAR = os.environ.get("LEGISTAR_BASE", "https://webapi.legistar.com/v1")
UA = "CouncilWatch/1.0 (+https://github.com/Carr-Sec/council-watch)"


# ---------------------------------------------------------------- helpers
def log(*a):
    print(*a, file=sys.stderr, flush=True)


class Blocked(Exception):
    """The city's data server refused the request (its firewall, usually temporary)."""


def get(url, accept="application/json", tries=4):
    # Waits 10s, 30s, then 60s between tries. Legistar's firewall sometimes refuses
    # requests from GitHub's servers for a while; a calm retry usually gets through.
    waits = [10, 30, 60]
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept})
            with urllib.request.urlopen(req, timeout=40) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise  # wrong city name: retrying won't help
            last = Blocked(f"HTTP {e.code}") if e.code in (403, 429) else e
        except Exception as e:  # network hiccups are common on city sites
            last = e
        if i == tries - 1:
            raise last
        log(f"  try {i + 1} failed ({last}), waiting {waits[min(i, 2)]}s")
        time.sleep(waits[min(i, 2)])


def get_json(url):
    return json.loads(get(url).decode("utf-8"))


def load_config(path):
    with open(path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}
    cfg.setdefault("days_back", 3)
    cfg.setdefault("days_ahead", 30)
    cfg.setdefault("read_agenda_pdfs", True)
    cfg.setdefault("places", [])
    cfg.setdefault("extra_keywords", [])
    cfg.setdefault("ignore_keywords", [])
    return cfg


def load_keywords(cfg):
    with open(os.path.join(ROOT, "keywords.yml"), encoding="utf-8") as f:
        groups = yaml.safe_load(f)
    ignore = {k.lower() for k in cfg["ignore_keywords"]}
    rules = []
    for g in groups:
        for term in g["terms"]:
            if term.lower() in ignore:
                continue
            rules.append({"term": term, "group": g["group"], "why": g["why"], "re": compile_term(term)})
    for term in cfg["extra_keywords"]:
        rules.append({"term": term, "group": "Your keywords", "why": "A keyword you added in config.yml.", "re": compile_term(term)})
    return rules


def compile_term(term):
    # whole words, flexible spaces and hyphens, case-insensitive; ALL-CAPS short terms stay case-sensitive
    body = r"[\s\-]+".join(re.escape(w) for w in term.split())
    flags = 0 if (term.isupper() and len(term) <= 5) else re.I
    return re.compile(r"(?<![A-Za-z0-9])" + body + r"(?![A-Za-z0-9])", flags)


def match(text, rules):
    hits = {}
    for r in rules:
        m = r["re"].search(text or "")
        if m:
            g = hits.setdefault(r["group"], {"why": r["why"], "terms": set(), "snippet": None})
            g["terms"].add(r["term"])
            if not g["snippet"]:
                s = max(0, m.start() - 120)
                g["snippet"] = re.sub(r"\s+", " ", (text or "")[s:m.end() + 160]).strip()
    return hits


def pdf_text(url, max_pages=80):
    try:
        from pypdf import PdfReader
        data = get(url, accept="application/pdf,*/*")
        reader = PdfReader(io.BytesIO(data))
        return "\n".join((p.extract_text() or "") for p in reader.pages[:max_pages])
    except Exception as e:
        log(f"  couldn't read PDF {url}: {e}")
        return ""


class Links(HTMLParser):
    def __init__(self, base):
        super().__init__()
        self.base, self.links, self.text, self._a = base, [], [], None

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            href = dict(attrs).get("href")
            if href:
                self._a = [urllib.parse.urljoin(self.base, href), ""]
                self.links.append(self._a)

    def handle_endtag(self, tag):
        if tag == "a":
            self._a = None

    def handle_data(self, d):
        self.text.append(d)
        if self._a is not None:
            self._a[1] += d


# ---------------------------------------------------------------- sources
def scan_legistar(place, cfg, rules):
    client = place["legistar"]
    today = dt.date.today()
    start = (today - dt.timedelta(days=cfg["days_back"])).isoformat()
    end = (today + dt.timedelta(days=cfg["days_ahead"])).isoformat()
    flt = f"EventDate ge datetime'{start}' and EventDate le datetime'{end}'"
    q = urllib.parse.urlencode({"$filter": flt, "$orderby": "EventDate asc"}, quote_via=urllib.parse.quote)
    token = place.get("token") or os.environ.get(place.get("token_env", "") or "_none_")
    if token:
        q += "&token=" + urllib.parse.quote(token)
    events = get_json(f"{LEGISTAR}/{client}/events?{q}")
    only = [b.lower() for b in place.get("bodies", [])]
    log(f"  {len(events)} meetings between {start} and {end}")
    alerts = []
    for ev in events:
        body = ev.get("EventBodyName") or "Meeting"
        if only and not any(b in body.lower() for b in only):
            continue
        date = (ev.get("EventDate") or "")[:10]
        link = ev.get("EventInSiteURL") or f"https://{client}.legistar.com/Calendar.aspx"
        items = []
        try:
            items = get_json(f"{LEGISTAR}/{client}/events/{ev['EventId']}/eventitems" + (f"?token={urllib.parse.quote(token)}" if token else ""))
        except Exception as e:
            log(f"  couldn't load items for meeting {ev.get('EventId')}: {e}")
        for it in items:
            text = " ".join(filter(None, [it.get("EventItemTitle"), it.get("EventItemMatterName"), it.get("EventItemActionText")]))
            hits = match(text, rules)
            if hits:
                alerts.append(make_alert(place, body, date, ev.get("EventTime"), ev.get("EventLocation"), link,
                                         ev.get("EventAgendaFile"), it.get("EventItemAgendaNumber"),
                                         it.get("EventItemMatterFile"), (it.get("EventItemTitle") or "").strip(), hits,
                                         key=f"legistar:{client}:{ev['EventId']}:{it.get('EventItemId')}"))
        # Agenda PDF catches things that only appear inside attachments or consent agendas
        if cfg["read_agenda_pdfs"] and ev.get("EventAgendaFile") and not any(a["meeting_link"] == link for a in alerts):
            text = pdf_text(ev["EventAgendaFile"])
            hits = match(text, rules)
            if hits:
                alerts.append(make_alert(place, body, date, ev.get("EventTime"), ev.get("EventLocation"), link,
                                         ev.get("EventAgendaFile"), None, None, "Found inside the agenda PDF", hits,
                                         key=f"legistar:{client}:{ev['EventId']}:pdf:{','.join(sorted(hits))}"))
    return alerts


def scan_page(place, cfg, rules):
    """For cities without Legistar: a page that lists agendas. Reads the page and any PDF links on it."""
    url = place["agenda_page"]
    html = get(url, accept="text/html,*/*").decode("utf-8", "replace")
    p = Links(url)
    p.feed(html)
    alerts = []
    page_hits = match(" ".join(p.text), rules)
    if page_hits:
        alerts.append(make_alert(place, place.get("name"), None, None, None, url, None, None, None,
                                 "Found on the agenda page", page_hits,
                                 key=f"page:{url}:{','.join(sorted(page_hits))}:{digest(' '.join(p.text))}"))
    pdfs = [l for l in p.links if re.search(r"\.pdf($|\?)|agenda|packet", l[0], re.I) and re.search(r"agenda|packet|\.pdf", (l[0] + l[1]), re.I)]
    for href, label in pdfs[: place.get("max_pdfs", 6)]:
        if not cfg["read_agenda_pdfs"]:
            break
        text = pdf_text(href)
        hits = match(text, rules)
        if hits:
            alerts.append(make_alert(place, place.get("name"), None, None, None, url, href, None, None,
                                     (label or "Agenda").strip()[:120], hits, key=f"pdf:{href}:{','.join(sorted(hits))}"))
    return alerts


def digest(s):
    return hashlib.sha1(s.encode("utf-8", "replace")).hexdigest()[:10]


def make_alert(place, body, date, time_, where, link, agenda, num, matter, title, hits, key):
    return {"key": key, "place": place.get("name") or place.get("legistar"), "body": body, "date": date, "time": time_,
            "where": where, "meeting_link": link, "agenda": agenda, "item_no": num, "matter": matter,
            "title": title, "hits": {g: {"why": h["why"], "terms": sorted(h["terms"]), "snippet": h["snippet"]} for g, h in hits.items()}}


# ---------------------------------------------------------------- output
def issue_for(a):
    groups = ", ".join(a["hits"])
    when = " ".join(filter(None, [a["date"], a["time"]]))
    title = f"[{a['place']}] {groups}" + (f" on the {when} agenda" if when else "")
    lines = [f"**{a['place']}**: {a['body'] or 'agenda'}" + (f" ({when})" if when else ""), ""]
    if a["where"]:
        lines.append(f"Where: {a['where']}")
    lines += [f"Item: {('#' + str(a['item_no']) + ' ') if a['item_no'] else ''}{a['title'] or '(see agenda)'}", ""]
    for g, h in a["hits"].items():
        lines += [f"### {g}", f"Matched: {', '.join(h['terms'])}", "", f"> {h['snippet']}", "", h["why"], ""]
    lines.append("**Links**")
    lines.append(f"- Meeting page: {a['meeting_link']}")
    if a["agenda"]:
        lines.append(f"- Agenda: {a['agenda']}")
    if a["matter"]:
        lines.append(f"- File number: {a['matter']}")
    lines += ["", "**What you can do:** read the item, check whether public comment is open, and email or show up before the vote. "
              "Agendas often post only days ahead, so this alert may be your whole window.", "",
              "_Council Watch found this by keyword. Some matches are harmless (renewals, unrelated uses of a word). Read the item before acting._"]
    return title[:250], "\n".join(lines)


def open_issue(a, repo, token, labels):
    title, body = issue_for(a)
    req = urllib.request.Request(f"{os.environ.get('GITHUB_API_URL', 'https://api.github.com')}/repos/{repo}/issues", method="POST",
                                 data=json.dumps({"title": title, "body": body, "labels": labels}).encode(),
                                 headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                                          "User-Agent": UA, "X-GitHub-Api-Version": "2022-11-28"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())["html_url"]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--config", default=os.path.join(ROOT, "config.yml"))
    ap.add_argument("--seen", default=os.path.join(ROOT, "seen.json"))
    ap.add_argument("--dry-run", action="store_true", help="print alerts instead of opening GitHub Issues")
    args = ap.parse_args()

    cfg = load_config(args.config)
    rules = load_keywords(cfg)
    seen = json.load(open(args.seen)) if os.path.exists(args.seen) else {}
    if not cfg["places"]:
        sys.exit("No places in config.yml yet. Add your city (see README).")

    found, failed, blocked = [], [], []
    for place in cfg["places"]:
        name = place.get("name") or place.get("legistar") or place.get("agenda_page")
        log(f"Checking {name}")
        try:
            if place.get("legistar"):
                found += scan_legistar(place, cfg, rules)
            elif place.get("agenda_page"):
                found += scan_page(place, cfg, rules)
            else:
                log("  skipped: needs `legistar:` or `agenda_page:`")
        except urllib.error.HTTPError as e:
            failed.append(name)
            log(f"  FAILED: {e}. Check the `legistar:` name for {name} in config.yml.")
        except Blocked as e:
            failed.append(name)
            blocked.append(name)
            log(f"  SKIPPED TODAY: {name}'s data server refused the request ({e}). It will try again tomorrow."
                " If this keeps happening, the city may need a token (see README).")
            print(f"::warning::{name}: data server refused the request today ({e}). Will retry tomorrow.")
        except Exception as e:
            failed.append(name)
            log(f"  FAILED: {e}")

    new = [a for a in found if a["key"] not in seen]
    log(f"{len(found)} matches, {len(new)} new")
    repo, token = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_TOKEN")
    for a in new:
        if args.dry_run or not (repo and token):
            t, b = issue_for(a)
            print("=" * 70 + f"\n{t}\n" + "-" * 70 + f"\n{b}\n")
            url = "dry-run"
        else:
            url = open_issue(a, repo, token, cfg.get("labels", ["council-watch"]))
            log(f"  opened {url}")
        seen[a["key"]] = {"at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), "issue": url}
    # Count days in a row where nothing loaded, so one bad day doesn't email you a failure.
    all_failed = bool(failed) and len(failed) == len(cfg["places"])
    streak = (seen.get("_status", {}).get("days_nothing_loaded", 0) + 1) if all_failed else 0
    seen["_status"] = {"days_nothing_loaded": streak, "last_run": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")}
    if not args.dry_run:
        with open(args.seen, "w") as f:
            json.dump(seen, f, indent=1, sort_keys=True)
    if all_failed:
        if len(blocked) == len(failed) and streak < 3:
            log(f"Nothing loaded today because the data servers refused the requests (day {streak} in a row). "
                "This is usually temporary; Council Watch will try again tomorrow.")
        else:
            sys.exit(f"Nothing has loaded for {streak} day(s) in a row. Check the names in config.yml, "
                     "or whether your city now needs a token (see README).")


if __name__ == "__main__":
    main()
