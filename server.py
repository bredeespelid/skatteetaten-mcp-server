"""
Skatteetaten MCP – søk og les i offentlige sider fra Skatteetaten.

Verktøy:
  - sok_skatteetaten:  søk i en egen indeks over skatteetaten.no (bygges ved oppstart)
  - les_side:          hent ren tekst fra en side på skatteetaten.no
  - hent_sats:         hent en side under skatteetaten.no/satser for et gitt år
  - les_skatte_abc:    hent et kapittel i Skatte-ABC (f.eks. "B-17")
  - viktige_sider:     kuratert liste over sentrale sider (utleie, bolig, formue, utflytting)

Tjenesten henter bare offentlige sider og respekterer robots.txt
(søkesidene /sok, /globalassets og /contentassets hentes ikke).
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
import re
import time
import threading
from urllib.parse import parse_qs, quote, unquote, urljoin, urldefrag, urlparse

import logging

import httpx
from bs4 import BeautifulSoup
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse
from starlette.routing import Route

logging.getLogger("httpx").setLevel(logging.WARNING)

USER_AGENT = (
    "skatteetaten-mcp/1.0 (privat oppslagsverktoy; "
    "+https://github.com/bredeespelid)"
)
ALLOWED_HOSTS = {
    "www.skatteetaten.no",
    "skatteetaten.no",
    "oppslag.rettskilder.skatteetaten.no",
}
# Fra https://www.skatteetaten.no/robots.txt
DISALLOWED_PREFIXES = (
    "/sok",
    "/nn/sok",
    "/en/search",
    "/globalassets",
    "/contentassets",
    "/selma",
    "/eksempler",
)
CACHE_TTL = 6 * 60 * 60
MAX_CHARS_DEFAULT = 12000

_cache: dict[str, tuple[float, str]] = {}
_client = httpx.Client(
    headers={"User-Agent": USER_AGENT, "Accept-Language": "nb-NO,nb;q=0.9,no;q=0.8"},
    timeout=20.0,
    follow_redirects=True,
)

# ---------------------------------------------------------------------------
# Kuraterte sider
# ---------------------------------------------------------------------------

VIKTIGE_SIDER = [
    {
        "tema": "Utflytting",
        "tittel": "Skattemessig emigrasjon – opphør av skatteplikten",
        "url": "https://www.skatteetaten.no/person/til-fra-norge/fra/skatt-ut-av-norge/skattemessig-emigrasjon/",
        "om": "Treårsregelen, 61-dagersgrensen, å disponere bolig, nærstående og femårsregelen.",
        "stikkord": "emigrasjon utflytting skatteplikt 61 dager tre år disponere bolig nærstående femårsregel",
    },
    {
        "tema": "Utflytting",
        "tittel": "Skatt når du flytter ut av Norge",
        "url": "https://www.skatteetaten.no/person/til-fra-norge/fra/skatt-ut-av-norge/",
        "om": "Oversikt over skatteplikt etter at du har flyttet, og forholdet til Folkeregisteret.",
        "stikkord": "flytte utlandet skatteplikt folkeregister utflytting",
    },
    {
        "tema": "Folkeregister",
        "tittel": "Flytte fra Norge (melde flytting)",
        "url": "https://www.skatteetaten.no/person/folkeregister/flytte/flytte-fra-norge/",
        "om": "Når og hvordan du melder flytting til utlandet. Seks månedersregelen.",
        "stikkord": "flyttemelding folkeregister utlandet seks måneder",
    },
    {
        "tema": "Utflytting",
        "tittel": "Bosted etter skatteavtale",
        "url": "https://www.skatteetaten.no/nn/person/skatt/hjelp-til-rett-skatt/utland/bosted-etter-skatteavtale/",
        "om": "Hvilket land du er bosatt i etter skatteavtalen når to land regner deg som bosatt.",
        "stikkord": "skatteavtale bosted usa dobbelt bosatt tie-breaker",
    },
    {
        "tema": "Formue",
        "tittel": "Formuesverdi av bolig – primær- og sekundærbolig",
        "url": "https://www.skatteetaten.no/person/skatt/hjelp-til-riktig-skatt/bolig-og-eiendeler/bolig-eiendom-tomt/formuesverdi/annen-bolig-sekundarbolig/om-formuesverdsettelse/",
        "om": "Definisjon av primær- og sekundærbolig, og eksempelet der barn og foreldre eier sammen.",
        "stikkord": "primærbolig sekundærbolig formuesverdi folkeregistrert eierandel foreldre barn",
    },
    {
        "tema": "Formue",
        "tittel": "Satser: formuesverdi bolig",
        "url": "https://www.skatteetaten.no/satser/formuesverdi-bolig/",
        "om": "Prosentsatser for primær- og sekundærbolig per år.",
        "stikkord": "sats formuesverdi bolig 25 prosent 100 prosent",
    },
    {
        "tema": "Formue",
        "tittel": "Formuesverdi av bolig og eiendom",
        "url": "https://www.skatteetaten.no/formuesverdi",
        "om": "Når du betaler formuesskatt, bunnfradrag, og eiendom når du bor i utlandet.",
        "stikkord": "formuesskatt bunnfradrag formue utlandet eiendom",
    },
    {
        "tema": "Gjeld",
        "tittel": "Lån og gjeldsrenter når du bor i utlandet",
        "url": "https://www.skatteetaten.no/person/til-fra-norge/verdier/lan/",
        "om": "Fradrag for gjeldsrenter knyttet til fast eiendom i Norge ved begrenset skatteplikt.",
        "stikkord": "gjeld renter fradrag utlandet begrenset skatteplikt",
    },
    {
        "tema": "Utleie",
        "tittel": "Utleie av bolig",
        "url": "https://www.skatteetaten.no/person/skatt/hjelp-til-riktig-skatt/bolig-og-eiendeler/bolig-eiendom-tomt/utleie/",
        "om": "Skatt på leieinntekt, egen bolig, sekundærbolig og utleie til nærstående.",
        "stikkord": "utleie leieinntekt skattefri egen bolig sekundærbolig nærstående",
    },
    {
        "tema": "Utleie",
        "tittel": "Skatte-ABC B-17: Bolig – utleie (fritaksbehandling)",
        "url": "https://oppslag.rettskilder.skatteetaten.no/rettskilder2/type/handboker/skatte-abc/gjeldende/skatteabc-B-17",
        "om": "Regler for skattefri utleie av egen bolig, sameie og vederlagsfri bruk.",
        "stikkord": "skatte-abc b-17 utleie fritak sameie vederlagsfri bruk",
    },
    {
        "tema": "Utleie",
        "tittel": "Skatte-ABC B-18: Bolig – utleie (regnskapsbehandling)",
        "url": "https://oppslag.rettskilder.skatteetaten.no/rettskilder2/type/handboker/skatte-abc/gjeldende/skatteabc-B-18",
        "om": "Skattepliktig utleie, fradragsberettigede kostnader og fordeling.",
        "stikkord": "skatte-abc b-18 regnskapsbehandling fradrag kostnader utleie",
    },
    {
        "tema": "Betaling",
        "tittel": "Forskuddsskatt for privatpersoner",
        "url": "https://www.skatteetaten.no/person/skatt/skattekort/forskuddsskatt/",
        "om": "Når og hvordan du betaler forskuddsskatt.",
        "stikkord": "forskuddsskatt terminer frister betale",
    },
    {
        "tema": "Satser",
        "tittel": "Alle satser",
        "url": "https://www.skatteetaten.no/satser/",
        "om": "Oversikt over satser og beløpsgrenser.",
        "stikkord": "satser beløpsgrenser bunnfradrag skattesats",
    },
]

# ---------------------------------------------------------------------------
# Hjelpefunksjoner
# ---------------------------------------------------------------------------


def _check_url(url: str) -> str:
    if url.startswith("/"):
        url = "https://www.skatteetaten.no" + url
    p = urlparse(url)
    if p.scheme not in ("http", "https") or p.hostname not in ALLOWED_HOSTS:
        raise ValueError(
            "Bare sider på skatteetaten.no (og oppslag.rettskilder.skatteetaten.no) kan hentes."
        )
    path = p.path.lower()
    if p.hostname != "oppslag.rettskilder.skatteetaten.no" and path.startswith(DISALLOWED_PREFIXES):
        raise ValueError("Denne stien er stengt for automatisk henting i Skatteetatens robots.txt.")
    return url.replace("http://", "https://", 1)


def _get(url: str) -> str:
    now = time.time()
    hit = _cache.get(url)
    if hit and now - hit[0] < CACHE_TTL:
        return hit[1]
    r = _client.get(url)
    r.raise_for_status()
    _cache[url] = (now, r.text)
    if len(_cache) > 300:
        for k in sorted(_cache, key=lambda k: _cache[k][0])[:50]:
            _cache.pop(k, None)
    return r.text


def _extract(html: str) -> tuple[str, str]:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg", "nav", "header", "footer", "form", "aside", "button"]):
        tag.decompose()
    title = ""
    if soup.find("h1"):
        title = soup.find("h1").get_text(" ", strip=True)
    elif soup.title:
        title = soup.title.get_text(" ", strip=True)
    root = soup.find("main") or soup.find(attrs={"role": "main"}) or soup.find("article") or soup.body or soup
    lines: list[str] = []
    for el in root.find_all(["h1", "h2", "h3", "h4", "p", "li", "td", "th", "dt", "dd", "pre"]):
        # hopp over elementer som ligger inni et annet element vi allerede tar med
        if el.find_parent(["li", "td", "th", "p", "dd"]) and el.name in ("p", "li"):
            continue
        txt = el.get_text(" ", strip=True)
        if not txt:
            continue
        if el.name in ("h1", "h2"):
            lines.append(f"\n## {txt}")
        elif el.name in ("h3", "h4"):
            lines.append(f"\n### {txt}")
        elif el.name == "li":
            lines.append(f"- {txt}")
        else:
            lines.append(txt)
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) < 200:  # reserve: all tekst i hovedelementet
        text = re.sub(r"\s+\n", "\n", root.get_text("\n", strip=True))
    return title, text


def _page(url: str, offset: int, max_chars: int) -> dict:
    url = _check_url(url)
    title, text = _extract(_get(url))
    max_chars = max(1000, min(max_chars, 40000))
    offset = max(0, offset)
    chunk = text[offset : offset + max_chars]
    nxt = offset + max_chars if offset + max_chars < len(text) else None
    return {
        "url": url,
        "tittel": title,
        "tekst": chunk,
        "total_lengde": len(text),
        "neste_offset": nxt,
        "kilde": "Skatteetaten (offentlig side). Sjekk alltid siden selv før du handler på den.",
    }


def _curated_matches(query: str, limit: int) -> list[dict]:
    words = [w for w in re.findall(r"\w+", query.lower()) if len(w) > 2]
    scored = []
    for s in VIKTIGE_SIDER:
        hay = f"{s['tittel']} {s['om']} {s['stikkord']} {s['tema']}".lower()
        score = sum(1 for w in words if w in hay)
        if score:
            scored.append((score, s))
    scored.sort(key=lambda x: -x[0])
    return [
        {"tittel": s["tittel"], "url": s["url"], "utdrag": s["om"], "kilde": "kuratert liste"}
        for _, s in scored[:limit]
    ]


# ---------------------------------------------------------------------------
# Egen søkeindeks (crawler offentlige sider, respekterer robots.txt)
# ---------------------------------------------------------------------------

SEED_URLS = [s["url"] for s in VIKTIGE_SIDER if "www.skatteetaten.no" in s["url"]] + [
    "https://www.skatteetaten.no/person/skatt/",
    "https://www.skatteetaten.no/person/skatt/hjelp-til-riktig-skatt/",
    "https://www.skatteetaten.no/person/skatt/hjelp-til-riktig-skatt/bolig-og-eiendeler/",
    "https://www.skatteetaten.no/person/til-fra-norge/",
    "https://www.skatteetaten.no/person/folkeregister/",
    "https://www.skatteetaten.no/person/skatt/skattemelding/",
    "https://www.skatteetaten.no/person/skatt/skattekort/",
    "https://www.skatteetaten.no/person/avgifter/dokumentavgift/",
    "https://www.skatteetaten.no/satser/",
]
CRAWL_PREFIXES = ("/person/", "/satser/", "/formuesverdi")
MAX_PAGES = int(os.environ.get("MAX_PAGES", "700"))
_index: dict[str, dict] = {}
_index_status = {"ferdig": False, "sider": 0}


def _norm(u: str) -> str | None:
    u = urldefrag(u)[0]
    p = urlparse(u)
    if p.hostname not in ("www.skatteetaten.no", "skatteetaten.no"):
        return None
    path = p.path
    low = path.lower()
    if low.startswith(DISALLOWED_PREFIXES) or low.startswith(("/en/", "/nn/", "/se/")):
        return None
    if not low.startswith(CRAWL_PREFIXES):
        return None
    if "/~/" in low or "/link/" in low or low.endswith(".aspx"):
        return None
    if re.search(r"\.(pdf|docx?|xlsx?|png|jpe?g|zip)$", low):
        return None
    if not path.endswith("/") and "." not in path.rsplit("/", 1)[-1]:
        path += "/"
    q = ("?" + p.query) if p.query and "year=" in p.query else ""
    return f"https://www.skatteetaten.no{path}{q}"


INDEX_FILE = Path(os.environ.get("INDEX_FILE", Path(__file__).with_name("index.json")))
INDEX_MAX_AGE_DAYS = int(os.environ.get("INDEX_MAX_AGE_DAYS", "30"))


def _save_index() -> None:
    try:
        INDEX_FILE.write_text(json.dumps({"laget": time.time(), "sider": _index}, ensure_ascii=False))
    except OSError as e:
        print("Kunne ikke lagre indeksen:", e, file=sys.stderr, flush=True)


def _load_index() -> bool:
    try:
        data = json.loads(INDEX_FILE.read_text())
    except (OSError, ValueError):
        return False
    if time.time() - data.get("laget", 0) > INDEX_MAX_AGE_DAYS * 86400:
        return False
    _index.update(data.get("sider", {}))
    _index_status.update(ferdig=True, sider=len(_index))
    return bool(_index)


def _start_index() -> None:
    """Laster lagret indeks hvis den er fersk, ellers bygges den i bakgrunnen."""
    if not _load_index():
        threading.Thread(target=_crawl, daemon=True).start()


def _crawl() -> None:
    queue = [u for u in (_norm(x) for x in SEED_URLS) if u]
    seen = set(queue)
    while queue and len(_index) < MAX_PAGES:
        url = queue.pop(0)
        try:
            html = _get(url)
        except Exception:  # noqa: BLE001
            continue
        soup = BeautifulSoup(html, "html.parser")
        for a in soup.find_all("a", href=True):
            n = _norm(urljoin(url, a["href"]))
            if n and n not in seen:
                seen.add(n)
                queue.append(n)
        title, text = _extract(html)
        heads = " ".join(re.findall(r"^#+ (.+)$", text, flags=re.M))
        _index[url] = {
            "tittel": title or url,
            "overskrifter": heads[:600],
            "tekst": text[:4000],
        }
        _index_status["sider"] = len(_index)
        time.sleep(0.25)
    _index_status["ferdig"] = True
    print(f"INDEKS ferdig: {len(_index)} sider", file=sys.stderr, flush=True)
    _save_index()


def _ord(s: str) -> list[str]:
    return [w for w in re.findall(r"\w+", s.lower()) if len(w) > 2]


def _index_search(query: str, limit: int) -> list[dict]:
    q = _ord(query)
    if not q:
        return []
    scored = []
    for url, d in _index.items():
        t, h, x, u = d["tittel"].lower(), d["overskrifter"].lower(), d["tekst"].lower(), url.lower()
        score = 0.0
        for w in q:
            score += 6 * (w in t) + 3 * (w in h) + 2 * (w in u) + min(x.count(w), 5) * 0.5
        if score > 0 and all(w in t + h + x + u for w in q):
            score += 5
        if score:
            scored.append((score, url, d))
    scored.sort(key=lambda z: -z[0])
    out = []
    for score, url, d in scored[:limit]:
        tekst = d["tekst"].replace("\n", " ")
        pos = min((tekst.lower().find(w) for w in q if w in tekst.lower()), default=0)
        utdrag = tekst[max(0, pos - 80) : pos + 220].strip()
        out.append({"tittel": d["tittel"], "url": url, "utdrag": utdrag, "kilde": "indeks"})
    return out

# ---------------------------------------------------------------------------
# MCP-server
# ---------------------------------------------------------------------------

mcp = FastMCP(
    "Skatteetaten",
    instructions=(
        "Søk og les i Skatteetatens offentlige sider (skatteetaten.no og Skatte-ABC). "
        "Bruk sok_skatteetaten for å finne sider, les_side for å lese en side, hent_sats for satser "
        "og les_skatte_abc for Skatte-ABC-kapitler. viktige_sider gir en kuratert liste om utleie, "
        "bolig, formuesskatt og utflytting. Svar alltid med lenke til siden du bygger på, og si "
        "at dette er generell informasjon, ikke en bindende vurdering fra Skatteetaten."
    ),
    stateless_http=True,
    json_response=True,
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)


@mcp.tool()
def sok_skatteetaten(sporsmal: str, maks_treff: int = 8) -> dict:
    """Søk etter sider på skatteetaten.no. Gi stikkord på norsk, f.eks. 'sekundærbolig formuesverdi'
    eller 'skattemessig emigrasjon 61 dager'. Returnerer titler, lenker og utdrag. Les en side med les_side."""
    maks_treff = max(1, min(maks_treff, 15))
    treff = _index_search(sporsmal, maks_treff)
    sett = {t["url"].rstrip("/") for t in treff}
    for k in _curated_matches(sporsmal, 5):
        if len(treff) >= maks_treff:
            break
        if k["url"].rstrip("/") not in sett:
            treff.append(k)
    merknad = None
    if not _index_status["ferdig"]:
        merknad = f"Søkeindeksen bygges fortsatt ({_index_status['sider']} sider så langt). Prøv igjen om litt for flere treff."
    return {"sporsmal": sporsmal, "treff": treff, "merknad": merknad}


@mcp.tool()
def les_side(url: str, offset: int = 0, maks_tegn: int = MAX_CHARS_DEFAULT) -> dict:
    """Hent ren tekst fra en side på skatteetaten.no eller oppslag.rettskilder.skatteetaten.no.
    Lange sider deles opp: bruk neste_offset for å lese videre."""
    try:
        return _page(url, offset, maks_tegn)
    except ValueError as e:
        return {"feil": str(e)}
    except httpx.HTTPStatusError as e:
        return {"feil": f"Siden svarte med {e.response.status_code}.", "url": url}
    except httpx.HTTPError as e:
        return {"feil": f"Kunne ikke hente siden ({type(e).__name__}).", "url": url}


@mcp.tool()
def hent_sats(sats: str, aar: int | None = None) -> dict:
    """Hent en satsside fra skatteetaten.no/satser, f.eks. sats='formuesverdi-bolig' eller 'formuesskatt'.
    aar er inntektsåret (valgfritt). Bruk sats='' for å liste alle satser."""
    slug = sats.strip().strip("/").lower()
    url = "https://www.skatteetaten.no/satser/" + (quote(slug) + "/" if slug else "")
    if aar:
        url += f"?year={int(aar)}"
    if not slug:
        try:
            soup = BeautifulSoup(_get(url), "html.parser")
            lenker = set()
            for a in soup.find_all("a", href=True):
                full = urljoin(url, a["href"]).split("?")[0]
                p = urlparse(full)
                if p.hostname and p.hostname.endswith("skatteetaten.no") and p.path.startswith("/satser/") and p.path.rstrip("/") != "/satser" and a.get_text(strip=True):
                    lenker.add((a.get_text(" ", strip=True), full))
            lenker = sorted(lenker)
            return {"satser": [{"navn": n, "url": u} for n, u in lenker]}
        except Exception as e:  # noqa: BLE001
            return {"feil": f"Kunne ikke hente satsoversikten ({type(e).__name__})."}
    return les_side(url)


@mcp.tool()
def les_skatte_abc(kapittel: str, offset: int = 0, maks_tegn: int = MAX_CHARS_DEFAULT) -> dict:
    """Hent et kapittel i Skatte-ABC (gjeldende utgave), f.eks. 'B-17' (utleie av egen bolig),
    'B-18' (regnskapsbehandlet utleie) eller 'B-11' (bolig, formue). Lange kapitler deles opp med offset."""
    k = kapittel.strip().upper().replace(" ", "-")
    if not re.fullmatch(r"[A-Z]-\d{1,3}", k):
        return {"feil": "Oppgi kapittel som bokstav-tall, f.eks. 'B-17'."}
    url = f"https://oppslag.rettskilder.skatteetaten.no/rettskilder2/type/handboker/skatte-abc/gjeldende/skatteabc-{k}"
    return les_side(url, offset, maks_tegn)


@mcp.tool()
def viktige_sider(tema: str | None = None) -> dict:
    """Kuratert liste over sentrale sider hos Skatteetaten om utleie, primær-/sekundærbolig,
    formuesskatt, forskuddsskatt og utflytting. Filtrer med tema (Utleie, Formue, Utflytting,
    Folkeregister, Gjeld, Betaling, Satser)."""
    sider = [
        {k: s[k] for k in ("tema", "tittel", "url", "om")}
        for s in VIKTIGE_SIDER
        if not tema or s["tema"].lower() == tema.lower()
    ]
    return {"sider": sider}


# ---------------------------------------------------------------------------
# HTTP-app
# ---------------------------------------------------------------------------


async def health(_: Request):
    return PlainTextResponse("ok")


async def status(_: Request):
    return JSONResponse(_index_status)


async def test_search(request: Request):
    q = request.query_params.get("q", "sekundærbolig")
    return JSONResponse(sok_skatteetaten(q, 5))


async def test_page(request: Request):
    u = request.query_params.get(
        "url", "https://www.skatteetaten.no/satser/formuesverdi-bolig/"
    )
    res = les_side(u, 0, 1500)
    return JSONResponse(res)


app = mcp.streamable_http_app()
if os.environ.get("CRAWL", "1") == "1" and "--stdio" not in sys.argv:
    _start_index()
app.router.routes.extend(
    [
        Route("/", health),
        Route("/health", health),
        Route("/test/sok", test_search),
        Route("/status", status),
        Route("/test/side", test_page),
    ]
)

def _selvtest() -> None:
    """Kjøres i bakgrunnen ved oppstart og skriver resultatet til loggen."""
    import json as _json
    for _ in range(120):
        if _index_status["ferdig"]:
            break
        time.sleep(5)
    print("SELVTEST indeks:", _index_status, file=sys.stderr, flush=True)
    try:
        r = sok_skatteetaten("sekundærbolig formuesverdi", 5)
        print("SELVTEST sok:", _json.dumps([(t["kilde"], t["url"]) for t in r["treff"]], ensure_ascii=False), r.get("merknad"), file=sys.stderr, flush=True)
    except Exception as e:  # noqa: BLE001
        print("SELVTEST sok feilet:", repr(e), file=sys.stderr, flush=True)
    for u in ("https://www.skatteetaten.no/satser/formuesverdi-bolig/",):
        r = les_side(u, 0, 400)
        print("SELVTEST side:", r.get("tittel"), r.get("total_lengde"), (r.get("tekst") or "")[:300].replace("\n", " | "), r.get("feil"), file=sys.stderr, flush=True)
    r = les_skatte_abc("B-17", 0, 300)
    print("SELVTEST abc:", r.get("tittel"), r.get("total_lengde"), (r.get("tekst") or "")[:200].replace("\n", " | "), r.get("feil"), file=sys.stderr, flush=True)
    r = hent_sats("")
    print("SELVTEST satser:", len(r.get("satser", [])), r.get("feil"), file=sys.stderr, flush=True)


if __name__ == "__main__":
    if "--stdio" in sys.argv:
        # Lokal bruk, f.eks. i Claude Code eller Claude Desktop
        _start_index()
        mcp.run("stdio")
        raise SystemExit(0)

    import uvicorn

    if os.environ.get("SELVTEST", "1") == "1":
        threading.Thread(target=_selvtest, daemon=True).start()

    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8000")))
