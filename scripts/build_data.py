#!/usr/bin/env python3
"""Build docs/papers.json for the research-profile table.

Sources
  * Papers + citation counts: Google Scholar profile (primary), OpenAlex (fallback / enrichment)
  * Quartile: SCImago Journal Rank "best quartile" (free CSV), matched by ISSN
  * Impact factor: official JIF from jif_manual.csv if present, else OpenAlex
    2-year mean citedness (an open IF-equivalent)
"""
import csv, io, json, os, re, sys, time, unicodedata, datetime as dt
from pathlib import Path
import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "papers.json"
MANUAL = ROOT / "jif_manual.csv"

SCHOLAR_ID = os.environ.get("SCHOLAR_ID", "KlFwPY4AAAAJ")
AUTHOR_NAME = os.environ.get("AUTHOR_NAME", "Pumidech Puthongkham")
OPENALEX_AUTHOR_ID = os.environ.get("OPENALEX_AUTHOR_ID", "")  # e.g. A5012345678 (optional)
ORCID = os.environ.get("ORCID", "0000-0001-9234-051X")                            # e.g. 0000-0000-0000-0000 (optional)
MAILTO = os.environ.get("CONTACT_EMAIL", "")                   # polite-pool for OpenAlex
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) research-profile-updater"}


def norm(s):
    s = unicodedata.normalize("NFKD", s or "").lower()
    s = re.sub(r"<[^>]+>", "", s)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def issn_key(s):
    return re.sub(r"[^0-9Xx]", "", s or "").upper()


def get(url, **kw):
    kw.setdefault("timeout", 40)
    kw.setdefault("headers", UA)
    r = requests.get(url, **kw)
    r.raise_for_status()
    return r


# ---------------------------------------------------------------- Google Scholar
def parse_scholar_html(html):
    soup = BeautifulSoup(html, "html.parser")
    rows = []
    for tr in soup.select("tr.gsc_a_tr"):
        a = tr.select_one("a.gsc_a_at")
        if not a:
            continue
        grays = tr.select("div.gs_gray")
        cit = tr.select_one("td.gsc_a_c a")
        yr = tr.select_one("td.gsc_a_y span")
        digits = lambda t: int(re.sub(r"\D", "", t.get_text()) or 0) if t else 0
        rows.append({
            "title": a.get_text(" ", strip=True),
            "scholar_venue": grays[1].get_text(" ", strip=True) if len(grays) > 1 else "",
            "citations_scholar": digits(cit),
            "year": digits(yr) or None,
        })
    return rows


def fetch_scholar():
    papers, start, size = [], 0, 100
    while True:
        url = (f"https://scholar.google.com/citations?user={SCHOLAR_ID}"
               f"&hl=en&view_op=list_works&sortby=pubdate&cstart={start}&pagesize={size}")
        html = get(url).text
        if "gsc_a_tr" not in html and start == 0:
            raise RuntimeError("Scholar returned no publication rows (blocked or CAPTCHA)")
        rows = parse_scholar_html(html)
        papers += rows
        if len(rows) < size:
            break
        start += size
        time.sleep(3)
    return papers


# ---------------------------------------------------------------- OpenAlex
def oa_params(extra=None):
    p = dict(extra or {})
    if MAILTO:
        p["mailto"] = MAILTO
    return p


def oa_find_author_id():
    if OPENALEX_AUTHOR_ID:
        return OPENALEX_AUTHOR_ID
    if ORCID:
        r = get("https://api.openalex.org/authors/https://orcid.org/" + ORCID,
                params=oa_params()).json()
        return r["id"].rsplit("/", 1)[-1]
    r = get("https://api.openalex.org/authors",
            params=oa_params({"search": AUTHOR_NAME, "per-page": 5})).json()
    for a in r.get("results", []):
        insts = " ".join(i["display_name"] for i in a.get("last_known_institutions") or [])
        if "chulalongkorn" in insts.lower():
            return a["id"].rsplit("/", 1)[-1]
    raise RuntimeError("Could not identify OpenAlex author; set ORCID or OPENALEX_AUTHOR_ID")


def oa_works_for_author(aid):
    works, cursor = [], "*"
    while cursor:
        r = get("https://api.openalex.org/works", params=oa_params({
            "filter": f"author.id:{aid}", "per-page": 100, "cursor": cursor,
            "select": "id,title,doi,publication_year,cited_by_count,type,primary_location"})).json()
        works += r["results"]
        cursor = r["meta"].get("next_cursor")
    return works


def oa_lookup_title(title):
    r = get("https://api.openalex.org/works", params=oa_params({
        "filter": f"title.search:{title[:200]}", "per-page": 5,
        "select": "id,title,doi,publication_year,cited_by_count,type,primary_location"})).json()
    key = norm(title)
    for w in r.get("results", []):
        if norm(w.get("title")) == key:
            return w
    return None


def oa_sources(source_ids):
    out, ids = {}, sorted(set(source_ids))
    for i in range(0, len(ids), 50):
        chunk = "|".join(ids[i:i + 50])
        r = get("https://api.openalex.org/sources", params=oa_params({
            "filter": f"openalex:{chunk}", "per-page": 50,
            "select": "id,display_name,issn_l,issn,summary_stats"})).json()
        for s in r.get("results", []):
            out[s["id"]] = s
    return out


# ---------------------------------------------------------------- Journal metrics
def load_scimago():
    """Return {issn_key: (quartile, sjr, year)}; empty dict if unavailable."""
    this_year = dt.date.today().year
    for year in range(this_year, this_year - 4, -1):
        try:
            txt = get(f"https://www.scimagojr.com/journalrank.php?year={year}&out=xls").text
        except Exception as e:
            print(f"  SCImago {year}: {e}", file=sys.stderr)
            continue
        rdr = csv.DictReader(io.StringIO(txt), delimiter=";")
        table = {}
        for row in rdr:
            q = (row.get("SJR Best Quartile") or "").strip()
            for i in re.split(r"[,\s]+", row.get("Issn") or ""):
                if i:
                    table[issn_key(i)] = (q if q.startswith("Q") else "", row.get("SJR", ""), year)
        if table:
            print(f"  SCImago {year}: {len(table)} ISSNs")
            return table
    return {}


def load_manual():
    """jif_manual.csv: issn,journal,jif,jif_year,quartile  (all but issn optional)."""
    table = {}
    if MANUAL.exists():
        lines = [l for l in MANUAL.read_text(encoding="utf-8").splitlines()
                 if l.strip() and not l.lstrip().startswith("#")]
        for row in csv.DictReader(lines):
            k = issn_key(row.get("issn"))
            if k:
                table[k] = row
    return table


# ---------------------------------------------------------------- Main
def build():
    # 1) OpenAlex is the primary list (reliable from CI); 2) Scholar only adds citation counts.
    aid = oa_find_author_id()
    ws = oa_works_for_author(aid)
    best = {}
    for w in ws:                                   # de-duplicate preprint/published pairs
        if not w.get("title"):
            continue
        k = norm(w["title"])
        has_src = bool((w.get("primary_location") or {}).get("source"))
        if k not in best or (has_src and not (best[k].get("primary_location") or {}).get("source")):
            best[k] = w
    print(f"OpenAlex: {len(best)} papers")

    scholar_cit, scholar_ok = {}, False
    try:
        for p in fetch_scholar():
            scholar_cit[norm(p["title"])] = p["citations_scholar"]
        scholar_ok = True
        print(f"Scholar: {len(scholar_cit)} papers (citation counts)")
    except Exception as e:
        print(f"Scholar unavailable ({e}); using OpenAlex citation counts", file=sys.stderr)

    records = [({"title": w["title"], "year": w.get("publication_year"),
                 "citations_scholar": scholar_cit.get(k), "scholar_venue": ""}, w)
               for k, w in best.items()]

    src_ids = [w["primary_location"]["source"]["id"] for _, w in records
               if w and (w.get("primary_location") or {}).get("source")]
    sources = oa_sources(src_ids) if src_ids else {}
    scimago = load_scimago()
    manual = load_manual()

    out = []
    for p, w in records:
        src = ((w or {}).get("primary_location") or {}).get("source") or {}
        full = sources.get(src.get("id"), {})
        issns = [issn_key(i) for i in (full.get("issn") or []) + [full.get("issn_l") or ""] if i]
        quart = sjr_year = None
        jif = jif_kind = jif_year = None
        for k in issns:
            if k in manual:
                m = manual[k]
                if m.get("jif"):
                    jif, jif_kind, jif_year = float(m["jif"]), "JIF", m.get("jif_year") or None
                if m.get("quartile"):
                    quart = m["quartile"].strip().upper()
            if not quart and k in scimago and scimago[k][0]:
                quart, sjr_year = scimago[k][0], scimago[k][2]
        if jif is None:
            mc = (full.get("summary_stats") or {}).get("2yr_mean_citedness")
            if mc is not None:
                jif, jif_kind = round(mc, 2), "OA-2yr"
        doi = (w or {}).get("doi") or ""
        out.append({
            "title": p["title"],
            "journal": full.get("display_name") or src.get("display_name") or p.get("scholar_venue") or "",
            "year": p.get("year") or (w or {}).get("publication_year"),
            "quartile": quart,
            "impact_factor": jif,
            "if_kind": jif_kind,          # "JIF" (official, manual) or "OA-2yr" (open equivalent)
            "if_year": jif_year,
            "citations": p["citations_scholar"] if p.get("citations_scholar") is not None
                         else (w or {}).get("cited_by_count", 0),
            "url": doi or ("" if not w else w.get("id", "")),
        })

    if not out:
        raise RuntimeError("No papers collected; keeping previous papers.json")
    out.sort(key=lambda r: (-(r["year"] or 0), -r["citations"]))
    payload = {
        "updated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d"),
        "source": "OpenAlex + Google Scholar citations" if scholar_ok else "OpenAlex",
        "scholar_id": SCHOLAR_ID,
        "papers": out,
    }
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Wrote {OUT} ({len(out)} papers)")


if __name__ == "__main__":
    build()
