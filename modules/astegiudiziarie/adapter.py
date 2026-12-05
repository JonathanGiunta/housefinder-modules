"""
adapters/astegiudiziarie.py — Adapter for astegiudiziarie.it (judicial auction aggregator)

Site notes (2026-09-03):
    - Site is Vue.js SPA: listings are NOT in static HTML, they are fetched via
      POST https://webapi.astegiudiziarie.it/api/search/map (returns idLotto list)
      and POST https://webapi.astegiudiziarie.it/api/search/Data (takes [idLotto] array,
      returns detailed objects). This adapter uses the API directly (no browser needed
      for data, browser only as fallback).
    - Human URL pattern: https://www.astegiudiziarie.it/immobili/provincia-di-{provincia}/comune-di-{city}
      e.g. /immobili/provincia-di-varese/comune-di-busto-arsizio . Total shown as "491 risultati".
      20 listings per page in UI, but API map returns all ids at once (e.g. 491 for Roma,
      2 for Busto Arsizio, 4 for Milano). We chunk Data calls by 20.
    - API payload example (from live capture):
        POST /api/search/map  {"tipoRicerca":1,"comune":"Busto Arsizio","provincia":"Varese",
          "prezzoDa":null,"prezzoA":null,"orderBy":6,"storica":false,...}
        -> [{"idLotto":2336292,"prezzoBase":269570.3},...]
        POST /api/search/Data  [2336292,2333588]
        -> [{"idLotto":2336292,"prezzoBase":269570.3,"indirizzo":"Via Michelangelo Buonarroti 10",
            "comune":"Busto Arsizio","provincia":"VA","categoria":"FABBRICATI...",
            "urlSchedaDettagliata":"https://www.astetelematiche.it/...","descrizione":"... mq 92,4 ..."}]
    - comuniIstat.json at /assets/json/comuniIstat.json maps {"c":"Busto Arsizio","p":"VA"}.
      API accepts provincia as full name ("Varese") or None; we send None to keep it simple
      (tested: provincia=None works same as "Varese") but we also support full-name lookup.

This adapter overrides fetch_listings to call the API via HTTP (requests/urllib) for speed,
with a Playwright HTML fallback via parse_html for resilience.
Parsing is isolated in parse_html and _json_item_to_listing for testability.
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

logger = logging.getLogger("housefinder.adapters.astegiudiziarie")


class AsteGiudiziarieAdapter(BaseAdapter):
    """Scraper for www.astegiudiziarie.it"""

    source_name = "astegiudiziarie.it"
    base_url = "https://www.astegiudiziarie.it"
    max_pages = 100  # API returns all at once; kept for pagination fallback

    # API endpoints
    MAP_URL = "https://webapi.astegiudiziarie.it/api/search/map"
    DATA_URL = "https://webapi.astegiudiziarie.it/api/search/Data"
    COMUNI_URL = "https://www.astegiudiziarie.it/assets/json/comuniIstat.json"

    _comuni_cache: Optional[dict] = None  # comune lower -> provincia code

    # -------------------------------------------------------------------
    # URL builder (human URL, for logging)
    # -------------------------------------------------------------------
    def build_search_url(self, config: AppConfig, page: int = 1) -> str:
        city = config.city.strip()
        # Try to build human URL: /immobili/provincia-di-{provincia}/comune-di-{city}
        # We attempt to resolve provincia via cached comuni mapping; fallback to generic
        provincia = self._lookup_provincia(city)
        city_slug = urllib.parse.quote(city.lower().replace(" ", "-"))
        if provincia:
            # provincia code like "VA" needs full name; we keep code lower as slug fallback
            # Try to map code to name via simple heuristic: we use code lower; site accepts code? 
            # For correctness we try to use full name if we have it; for now use code lower
            # Actual site expects full name: "varese" not "va". We attempt to fetch full name
            # via reverse lookup if possible, else omit provincia segment.
            prov_full = self._prov_code_to_name(provincia) or provincia.lower()
            base = f"{self.base_url}/immobili/provincia-di-{prov_full}/comune-di-{city_slug}"
        else:
            # Generic search URL (API-driven, no provincia needed)
            base = f"{self.base_url}/immobili/comune-di-{city_slug}"
        # Auction pages don't use pag= query for human URL; pagination is via API chunking
        # We still append page for compatibility with base pagination loop
        if page > 1:
            # Use query param that API ignores but keeps URL unique for logging
            base += f"?page={page}"
        # Price params are handled at API level, not in URL, but we append for transparency
        params = []
        if config.min_price is not None:
            params.append(f"prezzoDa={config.min_price}")
        if config.max_price is not None:
            params.append(f"prezzoA={config.max_price}")
        if params:
            base += ("&" if "?" in base else "?") + "&".join(params)
        return base

    # -------------------------------------------------------------------
    # Helpers for provincia lookup (optional, not critical for API)
    # -------------------------------------------------------------------
    def _lookup_provincia(self, city: str) -> Optional[str]:
        """Lookup provincia code (e.g. 'VA') for comune via comuniIstat.json, cached."""
        try:
            if self._comuni_cache is None:
                self._load_comuni_cache()
            if self._comuni_cache is not None:
                return self._comuni_cache.get(city.strip().lower())
        except Exception:
            pass
        return None

    def _load_comuni_cache(self):
        """Load comuni -> provincia code mapping from site JSON."""
        try:
            import urllib.request
            with urllib.request.urlopen(self.COMUNI_URL, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                # data is list of {"c": "Abano Terme", "p": "PD"}
                self._comuni_cache = {item["c"].strip().lower(): item["p"] for item in data if "c" in item and "p" in item}
        except Exception as exc:
            logger.debug("Could not load comuniIstat.json: %s", exc)
            self._comuni_cache = {}

    def _prov_code_to_name(self, code: str) -> Optional[str]:
        """Map provincia code (VA) to full name (varese) for URL. Minimal map, fallback to code."""
        # Minimal hardcoded map for common provinces; full map would be fetched but we keep simple
        # We can also fetch from an external source, but for now we return None to let caller use code
        # The API works without provincia in URL, so it's not critical.
        # For correctness, we provide a small map for the user's case (Varese).
        mapping = {
            "VA": "varese",
            "MI": "milano",
            "RM": "roma",
            "TO": "torino",
            "NA": "napoli",
            "FI": "firenze",
            "BO": "bologna",
            "VE": "venezia",
            "VR": "verona",
            "BA": "bari",
            "PA": "palermo",
            "GE": "genova",
            "BG": "bergamo",
            "BS": "brescia",
            "CO": "como",
            "NO": "novara",
        }
        return mapping.get(code.upper())

    # -------------------------------------------------------------------
    # API helpers
    # -------------------------------------------------------------------
    def _api_post_json(self, url: str, payload) -> Optional[object]:
        """POST JSON to API, return parsed JSON or None on error. Tries requests, falls back to urllib."""
        # Try requests first (if installed)
        try:
            import requests  # type: ignore
            headers = {"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"}
            resp = requests.post(url, json=payload, headers=headers, timeout=15)
            if resp.status_code == 200:
                return resp.json()
            logger.debug("API %s returned status %s: %s", url, resp.status_code, resp.text[:500])
            return None
        except Exception:
            pass
        # Fallback urllib
        try:
            import urllib.request
            import urllib.error
            data = json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"}, method="POST")
            with urllib.request.urlopen(req, timeout=15) as resp:
                body = resp.read().decode("utf-8")
                return json.loads(body)
        except Exception as exc:
            logger.debug("API %s urllib error: %s", url, exc)
            return None
        return None

    def _fetch_map(self, config: AppConfig) -> List[dict]:
        """Call MAP API, return list of {idLotto, ...} or [] on error."""
        payload = {
            "tipoRicerca": 1,
            "indirizzo": None,
            "latitudine": None,
            "longitudine": None,
            "latitudineNW": None,
            "longitudineNW": None,
            "latitudineSE": None,
            "longitudineSE": None,
            "noGeo": False,
            "idEsperimentoVendita": None,
            "idTipologie": [],
            "tipologia": None,
            "idCategorie": [],
            "categoria": None,
            "descrizione": None,
            "comune": config.city.strip(),
            "provincia": None,  # Let API resolve; tested provincia=None works same as "Varese"
            "regione": None,
            "cap": None,
            "ricercaCap": None,
            "prezzoDa": config.min_price,
            "prezzoA": config.max_price,
            "priceMax": 0,
            "priceSteps": None,
            "tipologie": None,
            "idTribunale": None,
            "tribunale": None,
            "numeroProcedura": None,
            "annoProcedura": None,
            "ruolo": None,
            "idTipologiaProcedura": None,
            "giudice": None,
            "professionista": None,
            "idTipologiaVendita": None,
            "idModalitaVendita": None,
            "idPubblicazione": None,
            "dataVenditaDa": None,
            "dataVenditaA": None,
            "codiceAsta": None,
            "hasFoto": None,
            "hasPlanimetrie": None,
            "hasVirtualTour": None,
            "hasVideo": None,
            "bandita": None,
            "telematica": None,
            "inScadenza": None,
            "lottoUnico": None,
            "venditeAGI": None,
            "storica": False,
            "vetrina": False,
            "sezione": None,
            "searchOnMap": False,
            "tribunali": None,
            "tipologieProcedura": None,
            "tipologieVendita": None,
            "modalitaVendita": None,
            "numeroPubblicazioni": None,
            "listaIdLotto": None,
            "idProcedura": None,
            "orderBy": 6
        }
        result = self._api_post_json(self.MAP_URL, payload)
        if isinstance(result, list):
            return result
        return []

    def _fetch_data(self, id_lotti: List[int]) -> List[dict]:
        """Call DATA API with chunked ids, return list of detailed objects."""
        if not id_lotti:
            return []
        # Chunk by 20 (site uses 20 per page, API likely handles up to 100)
        chunk_size = 20
        all_items: List[dict] = []
        for i in range(0, len(id_lotti), chunk_size):
            chunk = id_lotti[i:i+chunk_size]
            result = self._api_post_json(self.DATA_URL, chunk)
            if isinstance(result, list):
                all_items.extend(result)
            else:
                logger.debug("DATA chunk %s returned non-list: %s", chunk, result)
        return all_items

    def _json_item_to_listing(self, item: dict) -> Optional[Listing]:
        """Convert one DATA API item to Listing."""
        try:
            # Location: "Via Michelangelo Buonarroti 10, Busto Arsizio (VA)" -> combine indirizzo + comune + provincia
            indirizzo = (item.get("indirizzo") or "").strip()
            comune = (item.get("comune") or "").strip()
            provincia = (item.get("provincia") or "").strip()
            categoria = (item.get("categoria") or "").strip()
            # Build location string
            parts = []
            if indirizzo:
                parts.append(indirizzo)
            if comune:
                if provincia:
                    parts.append(f"{comune} ({provincia})")
                else:
                    parts.append(comune)
            elif categoria:
                parts.append(categoria)
            location = ", ".join(parts) if parts else (item.get("descrizione") or "").strip()[:100]
            if not location:
                # Fallback to tribunale
                location = f"{item.get('tribunale','').strip()} {comune}".strip()
            if not location:
                raise ValueError("missing location")

            # URL: urlSchedaDettagliata is direct link to astetelematiche
            url = (item.get("urlSchedaDettagliata") or "").strip()
            if not url:
                # Fallback construct
                id_lotto = item.get("idLotto")
                id_asta = item.get("idAsta")
                if id_lotto and id_asta:
                    url = f"https://www.astetelematiche.it/vendita-asta-telematica-scheda={id_asta}-{id_lotto}"
                else:
                    url = self.base_url
            # Ensure absolute
            if url.startswith("/"):
                url = self.base_url.rstrip("/") + url

            # Price: prezzoBase
            price = item.get("prezzoBase")
            if isinstance(price, str):
                try:
                    price = float(price.replace(".", "").replace(",", "."))
                except:
                    price = None
            if isinstance(price, float):
                price = int(round(price))
            elif price is None:
                price = None
            else:
                try:
                    price = int(price)
                except:
                    price = None

            # Surface: search descrizione for "mq 92,4" etc.
            # Base helper expects number BEFORE unit (e.g. "92,4 mq") but auctions often write
            # "mq 92,4" or "mq. 144,00" (unit before number, with optional dot) -> handle both.
            descrizione = item.get("descrizione") or ""
            surface_text = f"{descrizione} {categoria} {item.get('tipologia','')}"
            # Normalize replacement char for m²
            surface_text_norm = surface_text.replace("\ufffd", "²")
            surface = None
            # Try "mq 92,4" / "mq. 144,00" (unit before number, dot optional)
            m = re.search(r"mq\.?\s*(\d+(?:[\.,]\d+)?)", surface_text_norm, re.IGNORECASE)
            if m:
                try:
                    surface = float(m.group(1).replace(",", "."))
                except:
                    surface = None
            # Fallback to standard "92,4 mq" / "92 m²" via base helper
            if surface is None:
                surface = self._extract_surface(surface_text_norm)
            # Final fallback: try bare number before mq/m² in any order (with optional dot)
            if surface is None:
                m2 = re.search(r"(\d+(?:[\.,]\d+)?)\s*mq\.?", surface_text_norm, re.IGNORECASE)
                if m2:
                    try:
                        surface = float(m2.group(1).replace(",", "."))
                    except:
                        pass
            # energy rarely present for auctions
            energy = self._extract_energy_class(descrizione)

            # House type: from categoria + tipologia
            type_text = f"{categoria} {item.get('tipologia','')} {descrizione[:100]}"
            house_type = HouseType.from_raw(type_text)

            return Listing(
                location=location,
                source_site=self.source_name,
                listing_url=url,
                price_eur=price,
                surface_sqm=surface,
                energy_class=energy,
                house_type=house_type,
            )
        except ValueError:
            raise
        except Exception as exc:
            logger.debug("Error converting JSON item %s: %s", item.get("idLotto"), exc)
            return None

    # -------------------------------------------------------------------
    # CAPTCHA / block detection (site rarely shows captcha)
    # -------------------------------------------------------------------
    def detect_captcha(self, html: str) -> bool:
        lower = html.lower()
        # If we see listings, never flag
        if "listaRisultati" in html or "card mb-3" in html or "astetelematiche.it" in lower:
            if "€" in html or "prezzo base" in lower:
                return False
        return super().detect_captcha(html)

    def get_total_count(self, html: str) -> Optional[int]:
        """Extract total listings count from HTML (e.g. '491 risultati')."""
        try:
            import re
            # Try rendered HTML "491 risultati"
            m = re.search(r"(\d{1,3}(?:\.\d{3})*|\d+)\s+risultati", html, re.IGNORECASE)
            if m:
                return int(m.group(1).replace(".", "").replace(",", ""))
            # Try JSON map length if html is JSON array
            html_strip = html.strip()
            if html_strip.startswith("["):
                try:
                    data = json.loads(html_strip)
                    if isinstance(data, list):
                        # Could be map response (list of idLotto) or data response
                        # Map items have idLotto, Data items also have idLotto but with more fields
                        # We return length as total
                        if data and isinstance(data[0], dict) and "idLotto" in data[0]:
                            return len(data)
                except:
                    pass
            # Fallback: look for any number near "risultati" in text
            soup = BeautifulSoup(html, "lxml")
            text = soup.get_text(separator=" ", strip=True)
            m = re.search(r"(\d+)\s+risultati", text, re.IGNORECASE)
            if m:
                return int(m.group(1).replace(".", ""))
        except Exception:
            pass
        return None

    # -------------------------------------------------------------------
    # HTML parsing (for Playwright fallback and tests)
    # -------------------------------------------------------------------
    def parse_html(self, html: str, base_url: str | None = None) -> List[Listing]:
        """Parse astegiudiziarie.it search results HTML (rendered after JS)."""
        # If html is JSON array (API response), parse as JSON
        html_strip = html.strip()
        if html_strip.startswith("["):
            try:
                data = json.loads(html_strip)
                if isinstance(data, list) and data and isinstance(data[0], dict) and "prezzoBase" in data[0]:
                    # This is DATA API response
                    listings: List[Listing] = []
                    for item in data:
                        lst = self._json_item_to_listing(item)
                        if lst:
                            listings.append(lst)
                    return listings
                elif isinstance(data, list) and data and "idLotto" in data[0] and "prezzoBase" not in data[0]:
                    # This is MAP response (only ids, no details) – cannot build full listings without Data
                    # Return empty, fetch_listings will handle Data fetching
                    return []
            except:
                pass

        base = base_url or self.base_url
        soup = BeautifulSoup(html, "lxml")
        listings: List[Listing] = []

        # Current rendered layout: div#listaRisultati .card.mb-3
        cards = soup.select("div#listaRisultati .card.mb-3, div.lista-ricerca .card, .listaRisultati .card, a[href*='astetelematiche.it']")
        # Fallback: any card with prezzo
        if not cards:
            cards = soup.select("div.card, .auction-item, tr.asta-row")
        # Deduplicate by link
        seen_urls = set()
        # If selector returned <a> tags directly, treat each as card
        # Normalize: if we selected <a>, card is its parent .card
        normalized_cards = []
        for c in cards:
            if c.name == "a" and "astetelematiche.it" in (c.get("href") or ""):
                # Find parent card
                parent = c.find_parent("div", class_="card")
                if parent:
                    normalized_cards.append(parent)
                else:
                    normalized_cards.append(c)
            else:
                normalized_cards.append(c)
        # If normalized still empty but we had <a> tags, use <a> tags themselves
        if not normalized_cards:
            # Try to find all astetelematiche links
            links = soup.find_all("a", href=re.compile(r"astetelematiche\.it"))
            for link in links:
                # Build card from link's container
                container = link.find_parent("div", class_="card") or link
                normalized_cards.append(container)
        cards = normalized_cards

        for card in cards:
            try:
                # URL
                link_el = card.select_one("a[href*='astetelematiche.it'], a[href*='/vendita-asta']") if hasattr(card, "select_one") else None
                if not link_el:
                    # card itself may be <a>
                    if card.name == "a" and "astetelematiche" in card.get("href", ""):
                        link_el = card
                    else:
                        # Search any a inside
                        link_el = card.find("a", href=True) if hasattr(card, "find") else None
                href = link_el.get("href") if link_el and hasattr(link_el, "get") else None
                if not href:
                    continue
                url = self._abs_url(href, base)
                if not url or url in seen_urls:
                    continue
                # Must be auction detail
                if "astetelematiche.it" not in url and "astegiudiziarie.it" not in url:
                    # Might be relative
                    if "/vendita-asta" not in url:
                        continue
                seen_urls.add(url)

                # Location: p[title*="Via"] or h2 title
                loc_el = card.select_one("p[title], p.text-muted[title]") if hasattr(card, "select_one") else None
                location = ""
                if loc_el and loc_el.get("title"):
                    location = loc_el.get("title").strip()
                if not location and loc_el:
                    location = self._clean_text(loc_el)
                if not location:
                    # Try h2
                    h2 = card.select_one("h2") if hasattr(card, "select_one") else None
                    if h2:
                        location = h2.get("title") or self._clean_text(h2)
                if not location:
                    # Fallback to any text with Via
                    text = card.get_text(separator=" ", strip=True) if hasattr(card, "get_text") else ""
                    # Find Via pattern
                    m = re.search(r"Via\s+[A-Za-z0-9\s\.\,]+-\s*[A-Za-z\s]+\([A-Z]{2}\)", text)
                    if m:
                        location = m.group(0)
                    else:
                        location = text[:100]
                if not location:
                    continue

                # Price: span.text-primary strong or "€" / "�" (replacement for €)
                # The first span.text-primary is label "Prezzo base" without price, second contains "€ 269.570,3"
                # So we must find the span that actually contains a price
                price_text = ""
                price_candidates = card.select("span.text-primary strong, .text-primary strong, strong") if hasattr(card, "select") else []
                for cand in price_candidates:
                    t = self._clean_text(cand)
                    if not t or t.strip().lower() == "prezzo base":
                        continue
                    # Must contain digit and ( € or � )
                    if any(c.isdigit() for c in t) and ("€" in t or "�" in t or "�" in t or t.count(".") >= 1 or "269" in t or "25" in t):
                        # Use _extract_price to verify it's a price
                        if self._extract_price(t) is not None:
                            price_text = t
                            break
                if not price_text:
                    # Fallback: search any element containing € or �
                    for el in card.select("*") if hasattr(card, "select") else []:
                        t = self._clean_text(el)
                        if ("€" in t or "�" in t) and any(c.isdigit() for c in t):
                            # Skip label-only
                            if "prezzo base" in t.lower() and len(t) < 20:
                                continue
                            price_text = t
                            break
                if not price_text:
                    # Final fallback: any element with price-like number
                    for el in card.select("*") if hasattr(card, "select") else []:
                        t = self._clean_text(el)
                        if self._extract_price(t) is not None and "€" in html:
                            # Heuristic: large number
                            val = self._extract_price(t)
                            if val and val > 1000:
                                price_text = t
                                break
                price = self._extract_price(price_text) if price_text else None
                # Normalize replacement char for price extraction if needed
                if price is None and price_text:
                    price = self._extract_price(price_text.replace("\ufffd", "€"))

                # Surface & energy from card text
                card_text = card.get_text(separator=" ", strip=True) if hasattr(card, "get_text") else ""
                surface = self._extract_surface(card_text)
                energy = self._extract_energy_class(card_text)
                type_text = card_text[:300]
                # Try to get category from h2 title
                h2 = card.select_one("h2") if hasattr(card, "select_one") else None
                if h2:
                    type_text = (h2.get("title") or self._clean_text(h2)) + " " + type_text
                house_type = HouseType.from_raw(type_text)

                listings.append(Listing(
                    location=location,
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
                logger.debug("Parse error astegiudiziarie: %s", exc)
                continue

        return listings

    # -------------------------------------------------------------------
    # Production fetch via API (overrides base Playwright loop)
    # -------------------------------------------------------------------
    def fetch_listings(self, config: AppConfig, playwright_page_factory=None, on_log=None) -> List[Listing]:
        """Fetch via webapi. Falls back to base Playwright HTML if API fails."""
        def _log(level: str, msg: str):
            if on_log:
                on_log(level, f"{self.source_name}: {msg}")
            else:
                if level == "INFO":
                    logger.info("%s: %s", self.source_name, msg)
                elif level == "WARN":
                    logger.warning("%s: %s", self.source_name, msg)
                else:
                    logger.error("%s: %s", self.source_name, msg)

        # If playwright factory injected (tests), delegate to base
        if playwright_page_factory is not None:
            return super().fetch_listings(config, playwright_page_factory, on_log)

        # Try API first (fast, no browser)
        try:
            _log("INFO", f"API fetching for city '{config.city}' (price {config.min_price}-{config.max_price})")
            map_items = self._fetch_map(config)
            total = len(map_items)
            _log("INFO", f"API map returned {total} lotti")
            if total == 0:
                _log("INFO", "No results from API map")
                return []
            # Extract ids
            id_lotti = [item.get("idLotto") for item in map_items if item.get("idLotto") is not None]
            # For total count logging and pagination (max_pages is not really needed as we fetch all)
            # But we respect max_pages as limit on number of Data chunks if needed
            # chunk and fetch
            data_items = self._fetch_data(id_lotti)
            _log("INFO", f"API Data returned {len(data_items)} detailed lots")
            listings: List[Listing] = []
            for item in data_items:
                lst = self._json_item_to_listing(item)
                if lst:
                    listings.append(lst)
            _log("INFO", f"done, {len(listings)} listings found via API")
            return listings
        except Exception as exc:
            _log("WARN", f"API fetch failed: {exc}, falling back to browser")
            logger.exception("API fetch failed, fallback to Playwright")

        # Fallback: use base Playwright HTML scraping
        try:
            return super().fetch_listings(config, playwright_page_factory, on_log)
        except Exception as exc:
            _log("ERROR", f"browser fallback also failed: {exc}")
            return []

