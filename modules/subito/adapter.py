"""
adapters/subito.py — Adapter for subito.it (classifieds, includes private sellers)

Site notes (2026-09-03):
    - Current URL pattern (verified via websearch & Playwright for Busto Arsizio):
      https://www.subito.it/annunci-lombardia/vendita/immobili/varese/busto-arsizio/
      Pattern: /annunci-{regione}/vendita/immobili/{provincia}/{comune}/
      Old pattern /annunci-italia/... 404. Example 193-229 risultati for Busto.
      Price filters: ?ps={min}&pe={max} (ps=prezzo start, pe=end), pagination ?o={page} (1-indexed, o=2 for page2)
      Alternative: /annunci-lombardia/vendita/immobili/varese/busto-arsizio/?ps=50000&pe=600000&o=2
    - Listings in div.items__item (11 per page) + many ad widgets. Actual cards have
      <a href="https://www.subito.it/.../appartamento-...-varese-643097621.htm"> with
      title, price €, location "Busto Arsizio (VA)", surface "100 mq 3 Locali"
    - Total shown as "193 risultati" / "229 risultati" (h1 or div). Need to parse.
    - This adapter resolves comune->provincia via comuniIstat.json and provincia->regione via PROV_MAP,
      builds correct annuci-{regione} URL, handles ps/pe/o.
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

logger = logging.getLogger("housefinder.adapters.subito")


class SubitoAdapter(BaseAdapter):
    source_name = "subito.it"
    base_url = "https://www.subito.it"
    max_pages = 100

    COMUNI_URL = "https://www.astegiudiziarie.it/assets/json/comuniIstat.json"
    ALT_COMUNI_URL = "https://www.astegiudiziarie.it/assets/json/comuniIstat.json"
    _comuni_cache: Optional[dict] = None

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
            for url in [self.COMUNI_URL, self.ALT_COMUNI_URL]:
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

    def build_search_url(self, config: AppConfig, page: int = 1) -> str:
        city = config.city.strip()
        prov_code = self._lookup_provincia(city)
        city_slug = urllib.parse.quote(city.lower().replace(" ", "-"))
        if prov_code and prov_code in self.PROV_MAP:
            prov_slug, reg_slug = self.PROV_MAP[prov_code]
            # Use annunci-{regione} pattern
            base = f"{self.base_url}/annunci-{reg_slug}/vendita/immobili/{prov_slug}/{city_slug}/"
        else:
            # Fallback to annunci-italia (old, may 404 but try)
            base = f"{self.base_url}/annunci-italia/vendita/immobili/{city_slug}/"
        params = []
        if config.min_price is not None:
            params.append(f"ps={config.min_price}")
        if config.max_price is not None:
            params.append(f"pe={config.max_price}")
        if page > 1:
            params.append(f"o={page}")
        if params:
            base += "?" + "&".join(params)
        return base

    def get_total_count(self, html: str) -> Optional[int]:
        try:
            # Try __NEXT_DATA__ first (new layout)
            import re, json as js
            m = re.search(r'id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.DOTALL)
            if m:
                try:
                    data = js.loads(m.group(1))
                    total = data.get("props", {}).get("pageProps", {}).get("initialState", {}).get("items", {}).get("total")
                    if total is not None:
                        return int(total)
                except:
                    pass
            soup = BeautifulSoup(html, "lxml")
            text = soup.get_text(separator=" ", strip=True)
            m = re.search(r"(\d+)\s+risultati", text, re.I)
            if m:
                return int(m.group(1).replace(".", "").replace(",", ""))
            m2 = re.search(r'"totalResults"\s*:\s*(\d+)', html)
            if m2:
                return int(m2.group(1))
        except:
            pass
        return None

    def parse_html(self, html: str, base_url: str | None = None) -> List[Listing]:
        # Try __NEXT_DATA__ first (new layout with 30 per page)
        try:
            import re, json as js
            m = re.search(r'id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.DOTALL)
            if m:
                data = js.loads(m.group(1))
                items = data.get("props", {}).get("pageProps", {}).get("initialState", {}).get("items", {}).get("originalList")
                if isinstance(items, list) and items:
                    listings: List[Listing] = []
                    for item in items:
                        try:
                            # Each item is an AdItem
                            urls = item.get("urls", {})
                            href = urls.get("default") or urls.get("mobile") or ""
                            if not href:
                                continue
                            url = self._abs_url(href, base_url or self.base_url)
                            # Location from geo
                            geo = item.get("geo", {})
                            city = geo.get("city", {}).get("value") if isinstance(geo.get("city"), dict) else geo.get("city")
                            # geo has region, city, town
                            town = geo.get("town", {})
                            comune = ""
                            provincia = ""
                            if isinstance(town, dict):
                                comune = town.get("value") or town.get("friendlyName", "")
                                # town has cityId etc., but we can get provincia from city
                                city_obj = geo.get("city", {})
                                if isinstance(city_obj, dict):
                                    provincia = city_obj.get("shortName") or city_obj.get("value", "")
                            if not comune and isinstance(geo.get("city"), dict):
                                comune = geo["city"].get("value", "")
                            location = ""
                            # Features has address via geo, but also try to get Via from subject/body
                            # Use geo for location: e.g. "Busto Arsizio (VA)"
                            if comune and provincia:
                                # Try to get Via from body or subject
                                body = item.get("body", "") or item.get("subject", "")
                                # Look for Via in body
                                m_via = re.search(r"Via\s+[A-Za-z0-9\s\.,]+", body)
                                if m_via:
                                    location = f"{comune} ({provincia}), {m_via.group(0)}"
                                else:
                                    location = f"{comune} ({provincia})"
                            elif comune:
                                location = comune
                            if not location:
                                location = item.get("subject", "")[:80] or "N/A"
                            # Price from features /price
                            price = None
                            features = item.get("features", {})
                            if "/price" in features:
                                vals = features["/price"].get("values", [])
                                if vals and isinstance(vals, list):
                                    # vals is list of dicts with key
                                    for v in vals:
                                        if isinstance(v, dict) and "key" in v:
                                            try:
                                                price = int(v["key"].replace(".", "").replace(",", ""))
                                                break
                                            except:
                                                pass
                                        elif isinstance(v, str):
                                            price = self._extract_price(v)
                                            break
                            if price is None:
                                # Fallback to body
                                price = self._extract_price(item.get("body", "") or item.get("subject", ""))
                            # Surface from /size
                            surface = None
                            if "/size" in features:
                                vals = features["/size"].get("values", [])
                                if vals and isinstance(vals, list):
                                    for v in vals:
                                        if isinstance(v, dict) and "key" in v:
                                            try:
                                                surface = float(v["key"].replace(",", "."))
                                                break
                                            except:
                                                pass
                            if surface is None:
                                surface = self._extract_surface(item.get("body", "") or "")
                            # Energy from /energy_class.  Subito stores the APE
                            # label in "value" ("C", "G"); "key" is an internal
                            # numeric code ("800", "1200") and must never be used.
                            energy = None
                            if "/energy_class" in features:
                                vals = features["/energy_class"].get("values", [])
                                if vals:
                                    label = vals[0].get("value") or ""
                                    # Labels like "In attesa di certificazione"
                                    # mean the class is unknown -> store None.
                                    energy = self._extract_energy_class(label)
                            if not energy:
                                energy = self._extract_energy_class(item.get("body", "") or "")
                            # House type from category
                            cat = item.get("category", {})
                            cat_label = cat.get("label", "") if isinstance(cat, dict) else str(cat)
                            house_type = HouseType.from_raw(cat_label + " " + item.get("subject", "")[:50])
                            # Filter out non-immobili? Already filtered by search, but keep all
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
                            logger.debug(f"Parse error subito NEXT_DATA: {exc}")
                            continue
                    if listings:
                        return listings
        except Exception as exc:
            logger.debug(f"NEXT_DATA parse failed: {exc}")

        # Fallback to HTML parsing (old layout or if NEXT_DATA not found)
        # Normalize euro sign \x80
        html = html.replace("\x80", "€").replace("\ufffd", "€")
        base = base_url or self.base_url
        soup = BeautifulSoup(html, "lxml")
        listings: List[Listing] = []

        # Find all divs that look like cards: must contain price, location, and a link
        candidates = []
        for div in soup.find_all("div"):
            txt = div.get_text(separator=" ", strip=True)
            if "€" not in txt or len(txt) < 50 or len(txt) > 2000:
                continue
            if not re.search(r"\([A-Z]{2}\)", txt):
                continue
            a = div.find("a", href=re.compile(r"https://www\.subito\.it/.+/.+\.htm"))
            if not a:
                a = div.find("a", href=re.compile(r"subito\.it/.+\.htm"))
            if not a:
                continue
            href = a.get("href", "")
            if any(x in href for x in ["/info.", "/policies"]):
                continue
            if "smart-adv-lira" in str(div):
                continue
            candidates.append(div)

        # Deduplicate by href, keep smallest per href
        seen = {}
        for div in candidates:
            a = div.find("a", href=re.compile(r"subito\.it/.+\.htm"))
            href = a.get("href") if a else None
            if not href:
                continue
            if href not in seen or len(div.get_text()) < len(seen[href].get_text()):
                seen[href] = div
        cards = list(seen.values())
        # Fallback if still too few
        if len(cards) < 5:
            alt = [c for c in soup.select("div.items__item") if "€" in c.get_text() and c.find("a", href=re.compile(r"subito\.it/.+\.htm")) and "smart-adv-lira" not in str(c)]
            for c in alt:
                a = c.find("a", href=re.compile(r"subito\.it/.+\.htm"))
                href = a.get("href") if a else None
                if href and href not in seen:
                    seen[href] = c
                    cards.append(c)
        if not cards:
            cards = [c for c in soup.find_all("div") if "€" in c.get_text(separator=" ", strip=True) and re.search(r"\([A-Z]{2}\)", c.get_text()) and c.find("a", href=re.compile(r"subito\.it/.+\.htm"))]

        seen_urls = set()
        for card in cards:
            try:
                link_el = card.find("a", href=re.compile(r"subito\.it/.+\.htm"))
                if not link_el and card.name == "a" and card.get("href"):
                    link_el = card
                href = link_el.get("href") if link_el and hasattr(link_el, "get") else None
                if not href:
                    continue
                url = self._abs_url(href, base)
                if not url or url in seen_urls:
                    continue
                if "subito.it" not in url or ".htm" not in url:
                    continue
                seen_urls.add(url)

                card_text = card.get_text(separator=" ", strip=True).replace("\x80", "€")
                loc = ""
                m_loc = re.search(r"[A-Za-z\s]+\([A-Z]{2}\)", card_text)
                if m_loc:
                    loc = m_loc.group(0)
                    m_via = re.search(r"Via\s+[A-Za-z0-9\s\.,]+", card_text)
                    if m_via:
                        loc = f"{m_loc.group(0)}, {m_via.group(0)}"
                if not loc:
                    loc_el = card.select_one(".item-location, .ad-location, [data-testid='location']") if hasattr(card, "select_one") else None
                    loc = self._clean_text(loc_el) if loc_el else ""
                if not loc:
                    title_el = card.find("h2") or card.find("h3")
                    loc = self._clean_text(title_el) if title_el else card_text[:80]
                if not loc or len(loc) < 3:
                    continue
                price_text = ""
                price_el = None
                if hasattr(card, "select_one"):
                    price_el = card.select_one(".price, .item-price, [data-testid='price']")
                price_text = self._clean_text(price_el) if price_el else ""
                if not price_text or "€" not in price_text:
                    for el in card.find_all(string=re.compile(r"€")) if hasattr(card, "find_all") else []:
                        parent = el.parent
                        txt = self._clean_text(parent)
                        if "€" in txt:
                            price_text = txt
                            break
                    if not price_text:
                        m_price = re.search(r"[\d\.\,]+\s*€", card_text)
                        if m_price:
                            price_text = m_price.group(0)
                price = self._extract_price(price_text) if price_text else self._extract_price(card_text)

                surface = self._extract_surface(card_text)
                energy = self._extract_energy_class(card_text)
                title_text = ""
                if hasattr(card, "find"):
                    h2 = card.find("h2") or card.find("h3")
                    title_text = self._clean_text(h2) if h2 else card_text[:150]
                house_type = HouseType.from_raw(title_text)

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
                logger.debug(f"Parse error subito.it: {exc}")
                continue

        return listings
