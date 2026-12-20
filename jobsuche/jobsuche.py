"""Jobsuche ueber viele Portale -> eine deduplizierte CSV.

Quellen:
  DE:     arbeitsagentur (offizielle API), stepstone, xing,
          indeed / linkedin / google (via JobSpy), glassdoor (JobSpy, meist geblockt)
  Remote: arbeitnow, remotive, remoteok, himalayas, workingnomads, wwr (We Work Remotely)

Beispiele:
  python jobsuche.py "Projektmanager" "Berlin"
  python jobsuche.py "Projektmanager" "Berlin" --remote --out pm.csv
  python jobsuche.py "Data Analyst" "Deutschland" --sources arbeitsagentur,stepstone,remotive
  python jobsuche.py "Projektmanager" "Berlin" --keywords "projekt,project"   # Remote-Boards lokal filtern

Benoetigt: python-jobspy (bringt pandas/requests mit). Installation: pip install python-jobspy
"""
import argparse, csv, datetime as dt, html, json, re, sys, time, urllib.parse
import xml.etree.ElementTree as ET
import requests

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126 Safari/537.36")
S = requests.Session()
S.headers.update({"User-Agent": UA, "Accept-Language": "de-DE,de;q=0.9,en;q=0.8"})
FIELDS = ["source", "title", "company", "location", "remote", "date", "salary", "url", "snippet"]
GERMANY = ("deutschland", "germany", "bundesweit", "")


def job(source, title, company, location, url, date="", salary="", remote="", snippet=""):
    return {"source": source, "title": (title or "").strip(), "company": (company or "").strip(),
            "location": (location or "").strip(), "remote": remote, "date": str(date or "")[:10],
            "salary": salary or "", "url": url or "",
            "snippet": re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", snippet or "")))[:300]}


def epoch(x):
    try:
        return dt.datetime.fromtimestamp(int(x), dt.timezone.utc).date().isoformat()
    except Exception:
        return ""


def slug(s):
    s = s.lower().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


# ---------------- deutsche Portale ----------------
def arbeitsagentur(a):
    out, page = [], 1
    while len(out) < a.n:
        p = {"was": a.term + (" Homeoffice" if a.remote else ""), "size": min(50, a.n), "page": page, "veroeffentlichtseit": max(1, a.hours // 24),
             "angebotsart": 1}
        if a.location.lower() not in GERMANY:
            p.update(wo=a.location, umkreis=a.radius)
        r = S.get("https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc/v6/jobs", params=p,
                  headers={"X-API-Key": "jobboerse-jobsuche"}, timeout=30)
        r.raise_for_status()
        items = r.json().get("ergebnisliste") or []
        for j in items:
            loc = ", ".join(filter(None, [(l.get("adresse") or {}).get("ort") for l in j.get("stellenlokationen", [])]))
            sal = ""
            if j.get("gehaltsspanneVon"):
                sal = f"{j['gehaltsspanneVon']}-{j.get('gehaltsspanneBis', '')} EUR"
            out.append(job("arbeitsagentur", j.get("stellenangebotsTitel") or j.get("titel"), j.get("firma"), loc,
                           "https://www.arbeitsagentur.de/jobsuche/jobdetail/" + j.get("referenznummer", ""),
                           j.get("datumErsteVeroeffentlichung") or j.get("aktuelleVeroeffentlichungsdatum"), sal,
                           "", j.get("hauptberuf", "")))
        if len(items) < p["size"]:
            break
        page += 1
    return out[:a.n]


def stepstone(a):
    path = f"https://www.stepstone.de/jobs/{slug(a.term + (' remote' if a.remote else ''))}"
    if a.location.lower() not in GERMANY:
        path += f"/in-{slug(a.location)}"
    out, page = [], 1
    while len(out) < a.n and page <= 5:
        params = {"radius": a.radius, "page": page}
        if a.hours <= 24:
            params["ag"] = "age_1"
        elif a.hours <= 168:
            params["ag"] = "age_7"
        r = S.get(path, params=params, timeout=30)
        r.raise_for_status()
        r.encoding = "utf-8"
        m = re.search(r'window.__PRELOADED_STATE__\["app-unifiedResultlist"\] = (\{.*?\});\s*\n', r.text, re.S)
        if not m:
            raise RuntimeError("StepStone-Seitenstruktur nicht erkannt")
        items = json.loads(m.group(1)).get("searchResults", {}).get("items", [])
        for j in items:
            us = j.get("unifiedSalary") or {}
            sal = ""
            if us.get("min") or us.get("max"):
                sal = f"{us.get('min', '')}-{us.get('max', '')} {us.get('currency', '')}".strip()
            out.append(job("stepstone", j.get("title"), j.get("companyName"), j.get("location"), j.get("url"),
                           j.get("datePosted"), sal, "ja" if j.get("workFromHome") else "", j.get("textSnippet")))
        if not items:
            break
        page += 1
    return out[:a.n]


def xing(a):
    params = {"keywords": a.term + (" remote" if a.remote else "")}
    if a.location.lower() not in GERMANY:
        params.update(location=a.location, radius=a.radius)
    r = S.get("https://www.xing.com/jobs/search", params=params, timeout=30)
    r.raise_for_status()
    r.encoding = "utf-8"
    dec, out = json.JSONDecoder(), []
    for m in re.finditer(r'"VisibleJob:[^"]+":\{', r.text):
        try:
            o, _ = dec.raw_decode(r.text, m.end() - 1)
        except ValueError:
            continue
        s = o.get("salary") or {}
        sal = f"{s.get('minimum', '')}-{s.get('maximum', '')} {s.get('currency', '')}" if s.get("minimum") else ""
        if s.get("__typename") == "SalaryEstimate" and sal:
            sal += " (Schaetzung)"
        locs = ", ".join(dict.fromkeys(l.get("city", "") for l in (o.get("locations") or [o.get("location") or {}])))
        resp = "; ".join((((o.get("summaryV2") or {}).get("content") or {}).get("keyResponsibilities")) or [])
        out.append(job("xing", o.get("title"), (o.get("companyInfo") or {}).get("companyNameOverride"), locs,
                       o.get("url"), o.get("refreshedAt"), sal, "", resp))
    return out[:a.n]


def jobspy_sites(a, sites):
    from jobspy import scrape_jobs
    df = scrape_jobs(site_name=sites, search_term=a.term,
                     google_search_term=f"{a.term} Jobs in {a.location} seit letzter Woche",
                     location=a.location, country_indeed="Germany", distance=a.radius,
                     results_wanted=a.n, hours_old=a.hours, is_remote=a.remote)
    out = []
    for _, r in df.iterrows():
        g = lambda k: "" if str(r.get(k)) in ("nan", "None", "NaT") else r.get(k)
        sal = f"{g('min_amount')}-{g('max_amount')} {g('currency')} {g('interval')}".strip() if g("min_amount") else ""
        out.append(job(r["site"], g("title"), g("company"), g("location"), g("job_url"), g("date_posted"), sal,
                       "ja" if g("is_remote") is True else "", g("description")))
    return out


# ---------------- Remote-Boards ----------------
def arbeitnow(a):
    out = []
    for page in range(1, 6):
        r = S.get("https://www.arbeitnow.com/api/job-board-api", params={"page": page}, timeout=30)
        r.raise_for_status()
        for j in r.json().get("data", []):
            if a.remote and not j.get("remote"):
                continue
            out.append(job("arbeitnow", j["title"], j["company_name"], j.get("location"), j["url"],
                           epoch(j.get("created_at")), "", "ja" if j.get("remote") else "", j.get("description")))
    return out


def remotive(a):
    out = []
    for q in dict.fromkeys([a.term] + a.kws):
        r = S.get("https://remotive.com/api/remote-jobs", params={"search": q, "limit": 100}, timeout=30)
        r.raise_for_status()
        out += [job("remotive", j["title"], j["company_name"], j.get("candidate_required_location"), j["url"],
                    j.get("publication_date"), j.get("salary"), "ja", j.get("description"))
                for j in r.json().get("jobs", [])]
    return out


def remoteok(a):
    r = S.get("https://remoteok.com/api", timeout=30)
    r.raise_for_status()
    out = []
    for j in r.json()[1:]:
        sal = f"{j['salary_min']}-{j['salary_max']} USD" if j.get("salary_min") else ""
        out.append(job("remoteok", j.get("position"), j.get("company"), j.get("location"), j.get("url"),
                       j.get("date"), sal, "ja", " ".join(j.get("tags") or []) + " " + (j.get("description") or "")))
    return out


def himalayas(a):
    out = []
    for page in range(1, 4):
        r = S.get("https://himalayas.app/jobs/api/search",
                  params={"q": a.term, "country": "DE", "page": page}, timeout=30)
        r.raise_for_status()
        js = r.json().get("jobs") or []
        for j in js:
            sal = f"{j['minSalary']}-{j.get('maxSalary', '')} {j.get('currency') or ''}" if j.get("minSalary") else ""
            out.append(job("himalayas", j["title"], j.get("companyName"), ", ".join(j.get("locationRestrictions") or []),
                           j.get("applicationLink"), epoch(j.get("pubDate")), sal, "ja", j.get("excerpt")))
        if not js:
            break
    return out


def workingnomads(a):
    r = S.get("https://www.workingnomads.com/api/exposed_jobs/", timeout=30)
    r.raise_for_status()
    return [job("workingnomads", j["title"], j.get("company_name"), j.get("location"), j["url"], j.get("pub_date"),
                "", "ja", (j.get("tags") or "") + " " + (j.get("description") or "")) for j in r.json()]


def wwr(a):
    r = S.get("https://weworkremotely.com/remote-jobs.rss", timeout=30)
    r.raise_for_status()
    out = []
    for it in ET.fromstring(r.content).iter("item"):
        t = it.findtext("title") or ""
        comp, _, title = t.partition(": ")
        d = it.findtext("pubDate") or ""
        try:
            d = dt.datetime.strptime(d[:25].strip(), "%a, %d %b %Y %H:%M:%S").date().isoformat()
        except ValueError:
            pass
        out.append(job("wwr", title or t, comp, it.findtext("region"), it.findtext("link"), d, "", "ja",
                       (it.findtext("category") or "") + " " + (it.findtext("description") or "")))
    return out


SOURCES = {
    "arbeitsagentur": arbeitsagentur, "stepstone": stepstone, "xing": xing,
    "indeed": None, "linkedin": None, "google": None, "glassdoor": None,  # via JobSpy
    "arbeitnow": arbeitnow, "remotive": remotive, "remoteok": remoteok,
    "himalayas": himalayas, "workingnomads": workingnomads, "wwr": wwr,
}
JOBSPY = {"indeed", "linkedin", "google", "glassdoor"}
LOCAL_FILTER = {"arbeitnow", "remoteok", "workingnomads", "wwr", "remotive", "himalayas"}
DEFAULT = "arbeitsagentur,stepstone,xing,indeed,linkedin,google,arbeitnow,remotive,remoteok,himalayas,workingnomads,wwr"


def norm(s):
    s = (s or "").lower()
    s = re.sub(r"\((m|w|d|f|x|all genders|alle)[^)]*\)|m/w/d|w/m/d|m/f/d|all genders", " ", s)
    s = re.sub(r"\b(gmbh|ag|se|kg|co|mbh|ug|e\.v\.|inc|ltd|llc)\b", " ", s)
    return re.sub(r"[^a-z0-9äöüß]+", " ", s).strip()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("term"); p.add_argument("location", nargs="?", default="Deutschland")
    p.add_argument("--sources", default=DEFAULT, help="Komma-Liste, verfuegbar: " + ",".join(SOURCES))
    p.add_argument("--n", type=int, default=50, help="max. Treffer je Quelle")
    p.add_argument("--hours", type=int, default=168, help="nur Anzeigen der letzten X Stunden (wo moeglich)")
    p.add_argument("--radius", type=int, default=30, help="Umkreis in km")
    p.add_argument("--remote", action="store_true", help="nur Remote/Homeoffice")
    p.add_argument("--keywords", default="", help="Komma-Liste fuer lokalen Filter der Remote-Boards "
                                                  "(Default: Suchbegriff)")
    p.add_argument("--out", default="jobs.csv")
    a = p.parse_args()

    kws = a.kws = [k.strip().lower() for k in (a.keywords or a.term).split(",") if k.strip()]
    chosen = [s.strip() for s in a.sources.split(",") if s.strip()]
    rows, report = [], []
    js = [s for s in chosen if s in JOBSPY]
    for s in [s for s in chosen if s not in JOBSPY] + (["jobspy"] if js else []):
        t0 = time.time()
        try:
            got = jobspy_sites(a, js) if s == "jobspy" else SOURCES[s](a)
            if s in LOCAL_FILTER:
                got = [g for g in got if any(k in g["title"].lower() for k in kws)][:a.n]  # nur Titel
            rows += got
            if s == "jobspy":
                for x in js:
                    report.append((x, sum(r["source"] == x for r in got), ""))
            else:
                report.append((s, len(got), ""))
        except Exception as e:
            report.append((s, 0, f"FEHLER: {type(e).__name__}: {str(e)[:120]}"))
        print(f"  {s:15s} {time.time() - t0:5.1f}s", file=sys.stderr)

    seen, uniq = {}, []
    for r in rows:
        key = (norm(r["title"]), norm(r["company"]))
        if key in seen:
            if r["source"] not in seen[key]["source"]:
                seen[key]["source"] += "+" + r["source"]
            continue
        seen[key] = r
        uniq.append(r)
    uniq.sort(key=lambda r: r["date"], reverse=True)

    with open(a.out, "w", newline="", encoding="utf-8-sig") as f:  # utf-8-sig: Excel-kompatibel
        w = csv.DictWriter(f, fieldnames=FIELDS, delimiter=";")
        w.writeheader(); w.writerows(uniq)

    print("\nQuelle            Treffer")
    for s, n, err in report:
        print(f"  {s:15s} {n:5d}  {err}")
    print(f"\n{len(rows)} Treffer gesamt, {len(uniq)} nach Dubletten-Entfernung -> {a.out}")


if __name__ == "__main__":
    main()
