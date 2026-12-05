"""
adapters/asteannunci.py — Adapter for asteannunci.it (auction aggregator)

Site notes (2026-09-03):
    - Search is POST to https://www.asteannunci.it/ricerca with CSRF token and
      fields: _token, tipologia_lotto=1 (immobili), regione, provincia, comune,
      prezzo_da, prezzo_a, etc. On success it 302 redirects to
      https://www.asteannunci.it/aste-immobiliari/{regione}/{provincia}/c/{comune}?prezzo_a=...
      e.g. /aste-immobiliari/lombardia/varese/c/busto-arsizio?prezzo_a=600000
      or for Roma: /aste-immobiliari/lazio/roma?comune=Roma
      Title contains total: "Aste immobiliari in Busto Arsizio: 11 annunci"
      and JSON-LD ItemList numberOfItems per page (12) but total is in title.
    - Listings are in <a href="/aste/<id>/..."> cards with structure:
      <a href=".../aste/4592883/...">
        <div class="overflow-hidden rounded bg-white shadow">
          <div class="text-xl font-bold">Appartamento</div>
          <div>Busto arsizio (VA), Via baraggioli 3</div>
          <div>Prezzo base: € 245.760,00</div>
          <div>Tribunale di Busto Arsizio SENZA INCANTO</div>
        </div>
      </a>
      12 per page, pagination via /page/{n}?comune=... (path segment, not query).
      Example: /aste-immobiliari/lazio/roma/page/2?comune=Roma
    - This adapter uses direct HTTP POST/GET via requests (no browser needed for data),
      with Playwright HTML fallback. It resolves comune→provincia via comuniIstat.json
      and provincia→regione via hardcoded map.

Pagination: map total via title, per_page via first page listings count (12), needed = ceil(total/per_page)
"""

from __future__ import annotations

import json
import logging
import re
import urllib.parse
from typing import List, Optional

from bs4 import BeautifulSoup

from housefinder.adapters.base import BaseAdapter
from housefinder.config import AppConfig
from housefinder.models import HouseType, Listing

logger = logging.getLogger("housefinder.adapters.asteannunci")


class AsteAnnunciAdapter(BaseAdapter):
    source_name = "asteannunci.it"
    base_url = "https://www.asteannunci.it"
    max_pages = 100

    COMUNI_URL = "https://www.asteannunci.it/assets/json/comuniIstat.json"  # actually astegiudiziarie, but same format? Use astegiudiziarie's for now
    # For asteannunci, the comuni list is same structure, but we can reuse astegiudiziarie's
    # Fallback: use astegiudiziarie's comuni json
    ALT_COMUNI_URL = "https://www.astegiudiziarie.it/assets/json/comuniIstat.json"

    _comuni_cache: Optional[dict] = None

    # Hardcoded provincia code -> (provincia slug, regione slug)
    # Full list for all Italian provinces (code -> slug, regione)
    PROV_MAP = {
        "AG": ("agrigento", "sicilia"),
        "AL": ("alessandria", "piemonte"),
        "AN": ("ancona", "marche"),
        "AO": ("aosta", "valle-d-aosta"),
        "AR": ("arezzo", "toscana"),
        "AP": ("ascoli-piceno", "marche"),
        "AT": ("asti", "piemonte"),
        "AV": ("avellino", "campania"),
        "BA": ("bari", "puglia"),
        "BT": ("barletta-andria-trani", "puglia"),
        "BL": ("belluno", "veneto"),
        "BN": ("benevento", "campania"),
        "BG": ("bergamo", "lombardia"),
        "BI": ("biella", "piemonte"),
        "BO": ("bologna", "emilia-romagna"),
        "BZ": ("bolzano", "trentino-alto-adige"),
        "BS": ("brescia", "lombardia"),
        "BR": ("brindisi", "puglia"),
        "CA": ("cagliari", "sardegna"),
        "CL": ("caltanissetta", "sicilia"),
        "CB": ("campobasso", "molise"),
        "CE": ("caserta", "campania"),
        "CT": ("catania", "sicilia"),
        "CZ": ("catanzaro", "calabria"),
        "CH": ("chieti", "abruzzo"),
        "CO": ("como", "lombardia"),
        "CS": ("cosenza", "calabria"),
        "CR": ("cremona", "lombardia"),
        "KR": ("crotone", "calabria"),
        "CN": ("cuneo", "piemonte"),
        "EN": ("enna", "sicilia"),
        "FM": ("fermo", "marche"),
        "FE": ("ferrara", "emilia-romagna"),
        "FI": ("firenze", "toscana"),
        "FG": ("foggia", "puglia"),
        "FC": ("forli-cesena", "emilia-romagna"),
        "FR": ("frosinone", "lazio"),
        "GE": ("genova", "liguria"),
        "GO": ("gorizia", "friuli-venezia-giulia"),
        "GR": ("grosseto", "toscana"),
        "IM": ("imperia", "liguria"),
        "IS": ("isernia", "molise"),
        "SP": ("la-spezia", "liguria"),
        "AQ": ("l-aquila", "abruzzo"),
        "LT": ("latina", "lazio"),
        "LE": ("lecce", "puglia"),
        "LC": ("lecco", "lombardia"),
        "LI": ("livorno", "toscana"),
        "LO": ("lodi", "lombardia"),
        "LU": ("lucca", "toscana"),
        "MC": ("macerata", "marche"),
        "MN": ("mantova", "lombardia"),
        "MS": ("massa-carrara", "toscana"),
        "MT": ("matera", "basilicata"),
        "ME": ("messina", "sicilia"),
        "MI": ("milano", "lombardia"),
        "MO": ("modena", "emilia-romagna"),
        "MB": ("monza-e-della-brianza", "lombardia"),
        "NA": ("napoli", "campania"),
        "NO": ("novara", "piemonte"),
        "NU": ("nuoro", "sardegna"),
        "OR": ("oristano", "sardegna"),
        "PD": ("padova", "veneto"),
        "PA": ("palermo", "sicilia"),
        "PR": ("parma", "emilia-romagna"),
        "PV": ("pavia", "lombardia"),
        "PG": ("perugia", "umbria"),
        "PU": ("pesaro-e-urbino", "marche"),
        "PE": ("pescara", "abruzzo"),
        "PC": ("piacenza", "emilia-romagna"),
        "PI": ("pisa", "toscana"),
        "PT": ("pistoia", "toscana"),
        "PN": ("pordenone", "friuli-venezia-giulia"),
        "PZ": ("potenza", "basilicata"),
        "PO": ("prato", "toscana"),
        "RG": ("ragusa", "sicilia"),
        "RA": ("ravenna", "emilia-romagna"),
        "RC": ("reggio-calabria", "calabria"),
        "RE": ("reggio-emilia", "emilia-romagna"),
        "RI": ("rieti", "lazio"),
        "RN": ("rimini", "emilia-romagna"),
        "RM": ("roma", "lazio"),
        "RO": ("rovigo", "veneto"),
        "SA": ("salerno", "campania"),
        "SS": ("sassari", "sardegna"),
        "SV": ("savona", "liguria"),
        "SI": ("siena", "toscana"),
        "SR": ("siracusa", "sicilia"),
        "SO": ("sondrio", "lombardia"),
        "SU": ("sud-sardegna", "sardegna"),
        "TA": ("taranto", "puglia"),
        "TE": ("teramo", "abruzzo"),
        "TR": ("terni", "umbria"),
        "TO": ("torino", "piemonte"),
        "TP": ("trapani", "sicilia"),
        "TN": ("trento", "trentino-alto-adige"),
        "TV": ("treviso", "veneto"),
        "TS": ("trieste", "friuli-venezia-giulia"),
        "UD": ("udine", "friuli-venezia-giulia"),
        "VA": ("varese", "lombardia"),
        "VE": ("venezia", "veneto"),
        "VB": ("verbano-cusio-ossola", "piemonte"),
        "VC": ("vercelli", "piemonte"),
        "VR": ("verona", "veneto"),
        "VV": ("vibo-valentia", "calabria"),
        "VI": ("vicenza", "veneto"),
        "VT": ("viterbo", "lazio"),
    }

    def build_search_url(self, config: AppConfig, page: int = 1) -> str:
        # Build human URL for logging / browser fallback
        city = config.city.strip()
        prov_code = self._lookup_provincia(city)
        if prov_code and prov_code in self.PROV_MAP:
            prov_slug, reg_slug = self.PROV_MAP[prov_code]
            city_slug = urllib.parse.quote(city.lower().replace(" ", "-"))
            # Use c/ prefix for comune as seen for Busto
            base = f"{self.base_url}/aste-immobiliari/{reg_slug}/{prov_slug}/c/{city_slug}"
        else:
            # Fallback: use search with query param
            city_q = urllib.parse.quote(city)
            base = f"{self.base_url}/aste-immobiliari?comune={city_q}"
        if page > 1:
            base += f"/page/{page}"
        # Append price filters as query for transparency
        params = []
        if config.min_price is not None:
            params.append(f"prezzo_da={config.min_price}")
        if config.max_price is not None:
            params.append(f"prezzo_a={config.max_price}")
        if params:
            base += ("&" if "?" in base else "?") + "&".join(params)
        return base

    # -------------------------------------------------------------------
    # Helpers
    # -------------------------------------------------------------------
    def _lookup_provincia(self, city: str) -> Optional[str]:
        try:
            if self._comuni_cache is None:
                self._load_comuni_cache()
            if self._comuni_cache is not None:
                return self._comuni_cache.get(city.strip().lower())
        except:
            pass
        return None

    def _load_comuni_cache(self):
        try:
            import urllib.request, json as js
            # Try asteannunci's own comuni file first (if exists), fallback to astegiudiziarie's
            for url in [self.COMUNI_URL, self.ALT_COMUNI_URL, "https://www.astegiudiziarie.it/assets/json/comuniIstat.json"]:
                try:
                    with urllib.request.urlopen(url, timeout=10) as resp:
                        data = js.loads(resp.read().decode("utf-8"))
                        if isinstance(data, list) and data and "c" in data[0]:
                            self._comuni_cache = {item["c"].strip().lower(): item["p"] for item in data if "c" in item and "p" in item}
                            return
                except:
                    continue
            self._comuni_cache = {}
        except Exception as exc:
            logger.debug(f"Could not load comuni cache: {exc}")
            self._comuni_cache = {}

    def _get_csrf_and_session(self, session):
        """GET homepage to get CSRF token and cookies."""
        import re
        resp = session.get(self.base_url + "/", timeout=15)
        resp.raise_for_status()
        m = re.search(r'name="_token"[^>]*value="([^"]+)"', resp.text)
        if not m:
            # Try meta csrf-token
            m2 = re.search(r'name="csrf-token"[^>]*content="([^"]+)"', resp.text)
            if m2:
                return m2.group(1)
            raise ValueError("CSRF token not found")
        return m.group(1)

    def _fetch_page_via_post(self, session, config: AppConfig):
        """POST to /ricerca and follow redirect to get first results page HTML."""
        import re
        token = self._get_csrf_and_session(session)
        prov_code = self._lookup_provincia(config.city.strip())
        reg_slug = prov_slug = None
        if prov_code and prov_code in self.PROV_MAP:
            prov_slug, reg_slug = self.PROV_MAP[prov_code]
            # For payload we need full names with capital first? Site expects "Lombardia", "Varese", "Busto Arsizio" as entered
            # The values should be the display names, not slugs. Use original case.
            # Derive full names from slugs by title-casing
            # For regione, use e.g. Lombardia, for provincia use Varese
            # We can map code to full display name
            prov_full = prov_slug.replace("-", " ").title().replace(" E ", " e ").replace(" Della ", " della ").replace(" Di ", " di ")
            # Special cases: fix for known
            prov_full_map = {
                "VA": "Varese", "MI": "Milano", "RM": "Roma", "TO": "Torino", "NA": "Napoli",
                "FI": "Firenze", "BO": "Bologna", "VE": "Venezia", "VR": "Verona", "BA": "Bari",
                "PA": "Palermo", "GE": "Genova", "BG": "Bergamo", "BS": "Brescia", "CO": "Como",
                "MB": "Monza e della Brianza", "RM": "Roma"
            }
            prov_full = prov_full_map.get(prov_code, prov_full)
            reg_full_map = {
                "lombardia": "Lombardia", "lazio": "Lazio", "piemonte": "Piemonte", "veneto": "Veneto",
                "campania": "Campania", "sicilia": "Sicilia", "toscana": "Toscana", "emilia-romagna": "Emilia Romagna",
                "puglia": "Puglia", "liguria": "Liguria", "trentino-alto-adige": "Trentino Alto Adige",
                "friuli-venezia-giulia": "Friuli Venezia Giulia", "sardegna": "Sardegna", "calabria": "Calabria",
                "abruzzo": "Abruzzo", "marche": "Marche", "umbria": "Umbria", "basilicata": "Basilicata",
                "molise": "Molise", "valle-d-aosta": "Valle d'Aosta"
            }
            reg_full = reg_full_map.get(reg_slug, reg_slug.replace("-", " ").title())
        else:
            # Fallback: try to POST with only comune (may return global, but we try)
            # We will still attempt with comune only and let site handle
            reg_full = ""
            prov_full = ""
        payload = {
            "_token": token,
            "tipologia_lotto": "1",
            "regione": reg_full,
            "provincia": prov_full,
            "comune": config.city.strip(),
            "tipologia": "",
            "tribunale": "",
            "procedura": "",
            "prezzo_da": str(config.min_price) if config.min_price is not None else "",
            "prezzo_a": str(config.max_price) if config.max_price is not None else "",
            "keyword": "",
            "codice_inserzione": "",
        }
        # Remove empty regione/provincia if not known to avoid 404 with wrong values
        if not reg_full:
            payload.pop("regione", None)
        if not prov_full:
            payload.pop("provincia", None)
        resp = session.post(self.base_url + "/ricerca", data=payload, allow_redirects=True, timeout=20)
        resp.raise_for_status()
        return resp.text, resp.url

    # -------------------------------------------------------------------
    # Total count
    # -------------------------------------------------------------------
    def get_total_count(self, html: str) -> Optional[int]:
        try:
            import re, json as js
            soup = BeautifulSoup(html, "lxml")
            # Title: "Aste immobiliari in Busto Arsizio: 11 annunci"
            title = soup.find("title")
            if title:
                m = re.search(r"(\d+)\s+annunci", title.get_text(), re.I)
                if m:
                    return int(m.group(1))
            # H1
            h1 = soup.find("h1")
            if h1:
                m = re.search(r"(\d+)\s+annunci", h1.get_text(), re.I)
                if m:
                    return int(m.group(1))
            # JSON-LD ItemList numberOfItems is per page, not total, but title is total
            for sc in soup.find_all("script", type="application/ld+json"):
                txt = sc.string or sc.get_text()
                if not txt:
                    continue
                try:
                    data = js.loads(txt)
                    for g in data.get("@graph", []):
                        if g.get("@type") == "Organization":
                            continue
                        # Not reliable for total
                    # Fallback: search any number + annunci in html
                    m = re.search(r"(\d+)\s+annunci", txt, re.I)
                    if m:
                        return int(m.group(1))
                except:
                    pass
            # Generic fallback in full html
            m = re.search(r"(\d+)\s+annunci", html, re.I)
            if m:
                # Ensure it's near title or header, not footer
                # Check if number is plausible (1-10000)
                val = int(m.group(1))
                if 1 <= val <= 20000:
                    return val
        except:
            pass
        return None

    # -------------------------------------------------------------------
    # HTML parsing
    # -------------------------------------------------------------------
    def parse_html(self, html: str, base_url: str | None = None) -> List[Listing]:
        # Normalize Windows-1252 Euro sign \x80 and replacement char to € for price extraction
        html = html.replace("\x80", "€").replace("\ufffd", "€")
        base = base_url or self.base_url
        soup = BeautifulSoup(html, "lxml")
        listings: List[Listing] = []

        # JSON-LD ItemList also contains URLs, but we parse cards
        # Cards are <a href="/aste/..."> with inner div
        cards = soup.find_all("a", href=re.compile(r"/aste/\d+"))
        seen = set()
        for a in cards:
            try:
                href = a.get("href")
                if not href:
                    continue
                url = self._abs_url(href, base)
                if not url or url in seen:
                    continue
                # Filter to only aste immobiliari (tipologia_lotto 1)
                # The link text contains category, but we just take all
                if "/aste/" not in url:
                    continue
                seen.add(url)

                # The card's content is inside <a> -> need to extract location, price, etc.
                # Location is like "Busto arsizio (VA), Via baraggioli 3"
                # Find the div with location (contains "Via" and province code)
                card_text = a.get_text(separator=" ", strip=True)
                # Location: look for pattern "Comune (XX), Via ..."
                # In card, location is in a div after icon-map
                loc = ""
                # Try to find p/div with Via
                # The structure: <div>Busto arsizio (VA), Via baraggioli 3</div>
                # So we can search for Via
                m_loc = re.search(r"[A-Za-z\s]+\([A-Z]{2}\)\s*,\s*Via[^$]+?(?=Prezzo|$)", card_text, re.I)
                if m_loc:
                    loc = m_loc.group(0).strip()
                else:
                    # Fallback: find any line with Via
                    for line in card_text.split("Prezzo"):
                        if "Via" in line:
                            # Extract that line
                            m2 = re.search(r"Via.+", line, re.I)
                            if m2:
                                loc = m2.group(0).strip()
                                break
                if not loc:
                    # Try to find the div with class containing location
                    # In parsed a, the location div is second after title
                    # We can try to find all divs inside a
                    divs = a.find_all("div")
                    for d in divs:
                        txt = self._clean_text(d)
                        if "Via" in txt and "(" in txt and ")" in txt:
                            loc = txt
                            break
                if not loc:
                    # Fallback to card_text first 100 chars after title
                    loc = card_text[:120]
                # Clean loc
                loc = loc.split("Prezzo")[0].strip()
                if not loc:
                    continue
                # Ensure location contains city
                if len(loc) < 5:
                    continue

                # Price: "Prezzo base: € 245.760,00" (Euro may be \x80 in raw Windows-1252)
                # Normalize card_text for price
                card_text_norm = card_text.replace("\x80", "€")
                price = None
                m_price = re.search(r"Prezzo base:\s*[€\x80]\s*([\d\.\,]+)", card_text_norm, re.I)
                if m_price:
                    price = self._extract_price(m_price.group(1))
                if price is None:
                    # Fallback: find the div that contains "Prezzo base"
                    prezzo_div = None
                    for div in a.find_all("div"):
                        if "Prezzo base" in div.get_text():
                            prezzo_div = div
                            break
                    if prezzo_div:
                        price = self._extract_price(self._clean_text(prezzo_div).replace("\x80", "€"))
                if price is None:
                    # Fallback search for € in card
                    for el in a.find_all(string=re.compile(r"[€\x80]")):
                        txt = el.strip().replace("\x80", "€")
                        price = self._extract_price(txt)
                        if price:
                            break
                    if price is None:
                        price = self._extract_price(card_text_norm)

                # Surface: look for mq in card_text
                # Auctions often have "mq 5.796,00" etc. Use custom regex for mq before number
                surface = None
                # Try mq before number
                m_surf = re.search(r"mq\.?\s*([\d\.\,]+)", card_text, re.I)
                if m_surf:
                    try:
                        surface = float(m_surf.group(1).replace(".", "").replace(",", "."))
                    except:
                        pass
                if surface is None:
                    surface = self._extract_surface(card_text.replace("\ufffd", "²"))

                # Energy rarely for auctions
                energy = self._extract_energy_class(card_text)

                # House type from title: "Appartamento", "Terreno", etc.
                # Title is in <div class="text-xl font-bold">Appartamento</div>
                title_el = a.find("div", class_=re.compile(r"text-xl"))
                type_text = self._clean_text(title_el) if title_el else card_text[:100]
                house_type = HouseType.from_raw(type_text)

                listings.append(Listing(
                    location=loc,
                    source_site=self.source_name,
                    listing_url=url,
                    price_eur=price,
                    surface_sqm=surface,
                    energy_class=energy,
                    house_type=house_type,
                ))
            except ValueError:
                continue
            except Exception as exc:
                logger.debug(f"Parse error asteannunci: {exc}")
                continue
        return listings

    # -------------------------------------------------------------------
    # Production fetch via POST + pagination
    # -------------------------------------------------------------------
    def fetch_listings(self, config: AppConfig, playwright_page_factory=None, on_log=None) -> List[Listing]:
        def _log(level, msg):
            if on_log:
                on_log(level, f"{self.source_name}: {msg}")
            else:
                if level=="INFO":
                    logger.info(f"{self.source_name}: {msg}")
                elif level=="WARN":
                    logger.warning(f"{self.source_name}: {msg}")
                else:
                    logger.error(f"{self.source_name}: {msg}")

        if playwright_page_factory is not None:
            return super().fetch_listings(config, playwright_page_factory, on_log)

        # Try direct HTTP POST flow
        try:
            import requests
            sess = requests.Session()
            sess.headers.update({"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:128.0) Gecko/20100101 Firefox/128.0", "Accept":"text/html"})
            _log("INFO", f"POST fetching for city '{config.city}' (price {config.min_price}-{config.max_price})")
            html, final_url = self._fetch_page_via_post(sess, config)
            _log("INFO", f"POST -> {final_url} ({len(html)} chars)")
            total = self.get_total_count(html)
            listings = self.parse_html(html, self.base_url)
            _log("INFO", f"page 1: {len(listings)} listings, total {total}")
            if not listings and total is None:
                _log("WARN", "0 listings on first page, site structure may have changed")
                return listings
            if total is None:
                # No total, just return first page
                return listings
            per_page = len(listings) if listings else 12
            if per_page==0:
                return []
            needed = (total + per_page -1)//per_page
            _log("INFO", f"Numero Annunci: {total}, per_page {per_page} -> need {needed} pages (max {self.max_pages})")
            if needed <=1:
                return listings
            # Cap by max_pages
            if needed > self.max_pages:
                _log("INFO", f"Limiting to {self.max_pages} pages (total suggests {needed})")
                needed = self.max_pages
            # Fetch remaining pages via GET to /page/{n}?query
            # final_url is like https://.../c/busto-arsizio?prezzo_a=600000 or .../roma?comune=Roma
            # Split path and query
            from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
            split = urlsplit(final_url)
            base_path = split.path  # without query
            query = split.query
            # For pagination, site uses /page/{n}?query
            all_listings = listings.copy()
            import time, random
            for page in range(2, needed+1):
                # Build URL: base_path + /page/{n} + ?query
                paged_path = base_path.rstrip("/") + f"/page/{page}"
                paged_url = urlunsplit((split.scheme, split.netloc, paged_path, query, ""))
                _log("INFO", f"fetching page {page}/{needed} -- {paged_url}")
                try:
                    time.sleep(random.uniform(1.5, 3.0))
                    resp = sess.get(paged_url, timeout=20)
                    resp.raise_for_status()
                    page_html = resp.text
                    page_listings = self.parse_html(page_html, self.base_url)
                    if not page_listings:
                        _log("INFO", f"page {page}: no listings, stopping")
                        break
                    _log("INFO", f"page {page}: {len(page_listings)} listings")
                    # Deduplicate by URL
                    existing_urls = {l.listing_url for l in all_listings}
                    for lst in page_listings:
                        if lst.listing_url not in existing_urls:
                            all_listings.append(lst)
                            existing_urls.add(lst.listing_url)
                except Exception as e:
                    _log("WARN", f"page {page} failed: {e}")
                    break
                # Politeness
                time.sleep(random.uniform(1.0, 2.5))
            _log("INFO", f"done, {len(all_listings)} total listings")
            return all_listings
        except Exception as exc:
            _log("WARN", f"POST fetch failed: {exc}, falling back to browser")
            logger.exception("POST fetch failed")

        # Fallback to browser
        try:
            return super().fetch_listings(config, playwright_page_factory, on_log)
        except Exception as exc:
            _log("ERROR", f"browser fallback failed: {exc}")
            return []
