"""
adapters/portalevendite.py — Adapter for pvp.giustizia.it (Portale Vendite Pubbliche, Ministry of Justice)

Site notes (2026-09-03):
    - Official URL after migration: https://pvp.giustizia.it/pvp/ (old portalevenditepubbliche.giustizia.it 301)
    - User-provided working URL (GET, no POST needed for HTML page, but data via JS):
      https://pvp.giustizia.it/pvp/it/lista_annunci.page?searchType=searchForm&page=0&size=12&sortProperty=dataOraVendita,asc&sortAlpha=citta,asc&searchWith=Ricerca%20Geografica&localita=Busto%20Arsizio&codTipoLotto=IMMOBILI&raggioAzione=25&nazione=Italia&prezzoBaseAstaDa=1&prezzoBaseAstaA=2000000
      Only required: localita, prezzoBaseAstaDa/A. Raggio 25 includes nearby comuni.
    - Data is actually fetched via POST https://pvp.giustizia.it/ric-496b258c-986a1b71/ric-ms/ricerca/vendite?language=it&page=0&size=12&sort=dataOraVendita,asc&sort=citta,asc
      with JSON body:
        {"tipoLotto":"IMMOBILI","categoriaBene":[],"prezzoBaseAstaMin":1,"prezzoBaseAstaMax":2000000,"flagRicerca":1,"nazione":"Italia","localita":"Busto Arsizio","indirizzo":""}
      Response: {"body":{"content":[{id, tipoLotto, categoriaLotto, categoriaBene, indirizzo:{via,citta,provincia}, prezzoBaseAsta, descLotto, tribunale}], "totalElements":221, "totalPages":19, "number":0, "size":12}}
      12 per page, 221 total for Busto with 25km radius. Pagination via page query param.
    - This adapter uses direct API POST (no browser needed for data), with HTML fallback via lista_annunci.page.
    - Price in API is prezzoBaseAsta (float), surface in descLotto like "mq.12790" or "mq 92,4".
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

logger = logging.getLogger("housefinder.adapters.portalevendite")


class PortaleVenditeAdapter(BaseAdapter):
    source_name = "portalevenditepubbliche.giustizia.it"
    base_url = "https://pvp.giustizia.it"
    max_pages = 100  # API pagination, 12 per page, total 221 -> 19 pages for Busto
    api_url = "https://pvp.giustizia.it/ric-496b258c-986a1b71/ric-ms/ricerca/vendite"

    def build_search_url(self, config: AppConfig, page: int = 1) -> str:
        # User-provided working URL pattern (GET, for logging/browser fallback)
        # page is 1-indexed in adapter, but site uses 0-indexed page=0
        page_idx = max(0, page - 1)
        city_q = urllib.parse.quote(config.city.strip())
        # Use defaults: prezzo 1 - 2000000 if not set, size 12
        prezzo_da = config.min_price if config.min_price is not None else 1
        prezzo_a = config.max_price if config.max_price is not None else 2000000
        params = [
            "searchType=searchForm",
            f"page={page_idx}",
            "size=12",
            "sortProperty=dataOraVendita,asc",
            "sortAlpha=citta,asc",
            "searchWith=Ricerca%20Geografica",
            f"localita={city_q}",
            "codTipoLotto=IMMOBILI",
            "raggioAzione=25",
            "nazione=Italia",
            f"prezzoBaseAstaDa={prezzo_da}",
            f"prezzoBaseAstaA={prezzo_a}",
        ]
        query = "&".join(params)
        return f"{self.base_url}/pvp/it/lista_annunci.page?{query}"

    def get_total_count(self, html: str) -> Optional[int]:
        # Try to parse total from HTML title like "Risultati ricerca" is generic,
        # but API total is in JSON. For HTML fallback, look for totalElements in JSON embedded
        # or for "X annunci" in text.
        try:
            # If html is JSON (API response)
            html_strip = html.strip()
            if html_strip.startswith("{") and '"totalElements"' in html:
                try:
                    data = json.loads(html_strip)
                    body = data.get("body", {})
                    if isinstance(body, dict) and "totalElements" in body:
                        return int(body["totalElements"])
                except:
                    pass
            # Try HTML title like "Risultati ricerca" is not helpful, but check for totalElements in script
            m = re.search(r'"totalElements"\s*:\s*(\d+)', html)
            if m:
                return int(m.group(1))
            # Fallback: search for "221 annunci" etc.
            soup = BeautifulSoup(html, "lxml")
            text = soup.get_text(separator=" ", strip=True)
            m2 = re.search(r"(\d+)\s+annunci", text, re.I)
            if m2:
                val = int(m2.group(1))
                if 1 <= val <= 50000:
                    return val
        except:
            pass
        return None

    def _api_post(self, payload: dict, page: int = 0, size: int = 12) -> Optional[dict]:
        """POST to ric-ms API, return parsed JSON or None."""
        import urllib.request
        # Try requests first
        try:
            import requests
            url = f"{self.api_url}?language=it&page={page}&size={size}&sort=dataOraVendita,asc&sort=citta,asc"
            headers = {"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"}
            resp = requests.post(url, json=payload, headers=headers, timeout=20)
            if resp.status_code == 200:
                return resp.json()
            logger.debug(f"PVP API status {resp.status_code}: {resp.text[:500]}")
            return None
        except Exception:
            pass
        # Fallback urllib
        try:
            import urllib.request
            url = f"{self.api_url}?language=it&page={page}&size={size}&sort=dataOraVendita,asc&sort=citta,asc"
            data = json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"}, method="POST")
            with urllib.request.urlopen(req, timeout=20) as resp:
                body = resp.read().decode("utf-8")
                return json.loads(body)
        except Exception as exc:
            logger.debug(f"PVP API urllib error: {exc}")
            return None
        return None

    def _json_item_to_listing(self, item: dict) -> Optional[Listing]:
        try:
            indirizzo = item.get("indirizzo") or {}
            via = (indirizzo.get("via") or "").strip()
            citta = (indirizzo.get("citta") or "").strip()
            provincia = (indirizzo.get("provincia") or "").strip()
            # Build location
            parts = []
            if via:
                parts.append(via)
            elif citta:
                parts.append(citta)
            if citta and via and citta not in via:
                # via already contains citta? Check
                if citta.lower() not in via.lower():
                    parts.append(f"{citta} ({provincia})" if provincia else citta)
            elif citta and not via:
                parts.append(f"{citta} ({provincia})" if provincia else citta)
            elif not via and not citta:
                # Fallback to descLotto
                via = (item.get("descLotto") or "")[:80]
                parts.append(via)
            location = ", ".join(parts) if parts else "N/A"
            if not location or location.strip() == "":
                location = f"{citta} ({provincia})".strip() if citta else "N/A"
            if not location.strip():
                raise ValueError("missing location")

            # URL: detail page
            id_annuncio = item.get("id")
            url = f"https://pvp.giustizia.it/pvp/it/detail_annuncio.page?idAnnuncio={id_annuncio}" if id_annuncio else self.base_url

            # Price
            price = item.get("prezzoBaseAsta")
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

            # Surface from descLotto like "mq.12790" or "mq 92,4"
            desc = item.get("descLotto") or ""
            surface_text = f"{desc} {item.get('categoriaLotto','')} {' '.join(item.get('categoriaBene',[]))}"
            surface = None
            # Try mq before number with dot
            m = re.search(r"mq\.?\s*(\d+(?:[\.,]\d+)?)", surface_text, re.I)
            if m:
                try:
                    surface = float(m.group(1).replace(".", "").replace(",", ".") if m.group(1).count(".")>1 else m.group(1).replace(",", "."))
                    # Handle case like 12.790 -> 12790
                    # If original had dot as thousand sep and comma as decimal, the above may mis-handle
                    # For "12790" it's just 12790
                    # For "92,4" it's 92.4
                    # For "1.234,56" we did replace . -> "" then , -> .
                    # But for "12790" with no comma, it's fine
                    # For "5.796,00" -> "5796.00" -> 5796
                    raw = m.group(1)
                    if "," in raw:
                        # Italian: dot thousand, comma decimal
                        surface = float(raw.replace(".", "").replace(",", "."))
                    else:
                        surface = float(raw.replace(",", "."))
                except:
                    surface = None
            if surface is None:
                surface = self._extract_surface(surface_text.replace("\ufffd", "²").replace("\x80", "€"))

            energy = self._extract_energy_class(desc)

            type_text = f"{item.get('categoriaLotto','')} {' '.join(item.get('categoriaBene',[]))} {desc[:100]}"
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
            logger.debug(f"Error converting PVP item {item.get('id')}: {exc}")
            return None

    def parse_html(self, html: str, base_url: str | None = None) -> List[Listing]:
        # If html is JSON API response, parse it
        html_strip = html.strip()
        if html_strip.startswith("{") and '"body"' in html and '"content"' in html:
            try:
                data = json.loads(html_strip)
                body = data.get("body", {})
                content = body.get("content", [])
                listings: List[Listing] = []
                for item in content:
                    lst = self._json_item_to_listing(item)
                    if lst:
                        listings.append(lst)
                return listings
            except:
                pass
        # Fallback HTML parsing (for lista_annunci.page rendered HTML after JS - not server-rendered)
        # The page is Angular shell, so HTML parsing will likely find 0, but we keep it
        base = base_url or self.base_url
        soup = BeautifulSoup(html, "lxml")
        listings: List[Listing] = []
        # Try to find pvp cards (if any)
        cards = soup.select("div.risultato, tr.risultato, .lotto, .procedure-item, div.pvp-card, .result-item")
        if not cards:
            # Try generic
            cards = soup.find_all("a", href=re.compile(r"detail_annuncio"))
            # Convert to parent cards
            parents = []
            for a in cards:
                parent = a.find_parent("div", class_=re.compile(r"card|risultato|lotto"))
                parents.append(parent or a)
            cards = parents
        seen = set()
        for card in cards:
            try:
                link_el = card.select_one("a[href*='detail_annuncio']") if hasattr(card, "select_one") else None
                if not link_el and hasattr(card, "get"):
                    # card may be <a>
                    if card.name == "a" and "detail_annuncio" in card.get("href",""):
                        link_el = card
                href = link_el.get("href") if link_el and hasattr(link_el, "get") else None
                if not href:
                    continue
                url = self._abs_url(href, base)
                if not url or url in seen:
                    continue
                seen.add(url)
                # Location
                loc = ""
                # Try to find via text
                txt = card.get_text(separator=" ", strip=True) if hasattr(card, "get_text") else ""
                m = re.search(r"Via[^$]+?(?=Prezzo|Tribunale|Data|$)", txt, re.I)
                if m:
                    loc = m.group(0).strip()
                if not loc:
                    loc = txt[:120]
                if not loc:
                    continue
                # Price
                price = self._extract_price(txt)
                surface = self._extract_surface(txt)
                energy = self._extract_energy_class(txt)
                house_type = HouseType.from_raw(txt[:200])
                listings.append(Listing(location=loc, source_site=self.source_name, listing_url=url, price_eur=price, surface_sqm=surface, energy_class=energy, house_type=house_type))
            except:
                continue
        return listings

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

        # Try direct API
        try:
            _log("INFO", f"API fetching for localita '{config.city}' price {config.min_price}-{config.max_price}")
            prezzo_da = config.min_price if config.min_price is not None else 1
            prezzo_a = config.max_price if config.max_price is not None else 2000000
            payload = {
                "tipoLotto": "IMMOBILI",
                "categoriaBene": [],
                "prezzoBaseAstaMin": prezzo_da,
                "prezzoBaseAstaMax": prezzo_a,
                "flagRicerca": 1,
                "nazione": "Italia",
                "localita": config.city.strip(),
                "indirizzo": ""
            }
            # First page to get total
            first = self._api_post(payload, page=0, size=12)
            if not first or "body" not in first:
                _log("WARN", f"API no body: {first}")
                raise ValueError("API no body")
            body = first["body"]
            total = body.get("totalElements")
            total_pages = body.get("totalPages")
            content = body.get("content", [])
            _log("INFO", f"API page 0: {len(content)} listings, total {total} pages {total_pages}")
            listings: List[Listing] = []
            for item in content:
                lst = self._json_item_to_listing(item)
                if lst:
                    listings.append(lst)
            if total is None:
                return listings
            # Pagination: page is 0-indexed, we already did 0, need 1..totalPages-1
            # Respect max_pages (100)
            max_fetch = min(total_pages, self.max_pages) if total_pages else self.max_pages
            # Already fetched page 0, fetch remaining
            import time, random
            for page in range(1, max_fetch):
                # Check if we already have total
                if len(listings) >= total:
                    break
                time.sleep(random.uniform(0.8, 1.5))
                _log("INFO", f"fetching page {page+1}/{total_pages} (0-indexed {page})")
                resp = self._api_post(payload, page=page, size=12)
                if not resp or "body" not in resp:
                    _log("WARN", f"page {page} no body")
                    break
                c = resp["body"].get("content", [])
                if not c:
                    _log("INFO", f"page {page} empty, stopping")
                    break
                for item in c:
                    lst = self._json_item_to_listing(item)
                    if lst:
                        # Dedup
                        if lst.listing_url not in {l.listing_url for l in listings}:
                            listings.append(lst)
                _log("INFO", f"page {page}: {len(c)} listings, total so far {len(listings)}")
                if len(c) < 12:
                    # Last page may be partial, but continue until total
                    pass
            _log("INFO", f"done, {len(listings)} total listings (expected {total})")
            return listings
        except Exception as exc:
            _log("WARN", f"API fetch failed: {exc}, falling back to browser")
            logger.exception("PVP API failed")

        # Fallback to browser via base
        try:
            return super().fetch_listings(config, playwright_page_factory, on_log)
        except Exception as exc:
            _log("ERROR", f"browser fallback failed: {exc}")
            return []
