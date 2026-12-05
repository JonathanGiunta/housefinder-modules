"""
adapters/engelvoelkers.py — Adapter for engelvoelkers.com

Site notes (2026-09-03):
    - URL: https://www.engelvoelkers.com/it/it/proprieta/res/vendita/immobili/lombardia/busto-arsizio
      Pattern: /it/it/proprieta/res/vendita/immobili/{regione}/{comune}
      e.g. /it/it/proprieta/res/vendita/immobili/puglia/bari
      Verified: Busto Arsizio -> 97 risultati, 35 listings on first page (via __NEXT_DATA__ searchModule.initialSearchResults.listingsTotal)
    - Data in __NEXT_DATA__ JSON:
      props.pageProps.searchModule.initialSearchResults.listingsTotal = 97
      props.pageProps.searchModule.initialSearchResults.listings = [{listing:{id, price:{salesPrice:{min,max}}, area:{livingSurface, plotSurface, totalSurface}, addressComponents, shopName}}]
      Also dehydratedState.queries[0].state.data.listingsTotal + listings
      Each listing has price salesPrice, surface livingSurface/totalSurface, location via addressComponents
      Pagination: page is 0-indexed in JSON (page:0 for first), HTML has buttons 1,2,3
      Search radius 10km (initialFilters.searchRadius:10, placeIds:["ChIJQ7SGUJCLhkcRbp6Og_a8GEY"])
    - HTML fallback: <article data-testid="search-components_result-card_..."> with price, location, surface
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

logger = logging.getLogger("housefinder.adapters.engelvoelkers")


class EngelVoelkersAdapter(BaseAdapter):
    source_name = "engelvoelkers.com"
    base_url = "https://www.engelvoelkers.com"
    max_pages = 100

    # Reuse PROV_MAP from other adapters for region lookup
    PROV_MAP = {
        "AG": ("agrigento", "sicilia"), "AL": ("alessandria", "piemonte"), "AN": ("ancona", "marche"),
        "AO": ("aosta", "valle-d-aosta"), "AR": ("arezzo", "toscana"), "AP": ("ascoli-piceno", "marche"),
        "AT": ("asti", "piemonte"), "AV": ("avellino", "campania"), "BA": ("bari", "puglia"),
        "BT": ("barletta-andria-trani", "puglia"), "BL": ("belluno", "veneto"), "BN": ("benevento", "campania"),
        "BG": ("bergamo", "lombardia"), "BI": ("biella", "piemonte"), "BO": ("bologna", "emilia-romagna"),
        "BZ": ("bolzano", "trentino-alto-adige"), "BS": ("brescia", "lombardia"), "BR": ("brindisi", "puglia"),
        "CA": ("cagliari", "sardegna"), "CL": ("caltanissetta", "sicilia"), "CB": ("campobasso", "molise"),
        "CE": ("caserta", "campania"), "CT": ("catania", "sicilia"), "CZ": ("catanzaro", "calabria"),
        "CH": ("chieti", "abruzzo"), "CO": ("como", "lombardia"), "CS": ("cosenza", "calabria"),
        "CR": ("cremona", "lombardia"), "KR": ("crotone", "calabria"), "CN": ("cuneo", "piemonte"),
        "EN": ("enna", "sicilia"), "FM": ("fermo", "marche"), "FE": ("ferrara", "emilia-romagna"),
        "FI": ("firenze", "toscana"), "FG": ("foggia", "puglia"), "FC": ("forli-cesena", "emilia-romagna"),
        "FR": ("frosinone", "lazio"), "GE": ("genova", "liguria"), "GO": ("gorizia", "friuli-venezia-giulia"),
        "GR": ("grosseto", "toscana"), "IM": ("imperia", "liguria"), "IS": ("isernia", "molise"),
        "SP": ("la-spezia", "liguria"), "AQ": ("l-aquila", "abruzzo"), "LT": ("latina", "lazio"),
        "LE": ("lecce", "puglia"), "LC": ("lecco", "lombardia"), "LI": ("livorno", "toscana"),
        "LO": ("lodi", "lombardia"), "LU": ("lucca", "toscana"), "MC": ("macerata", "marche"),
        "MN": ("mantova", "lombardia"), "MS": ("massa-carrara", "toscana"), "MT": ("matera", "basilicata"),
        "ME": ("messina", "sicilia"), "MI": ("milano", "lombardia"), "MO": ("modena", "emilia-romagna"),
        "MB": ("monza-e-della-brianza", "lombardia"), "NA": ("napoli", "campania"), "NO": ("novara", "piemonte"),
        "NU": ("nuoro", "sardegna"), "OR": ("oristano", "sardegna"), "PD": ("padova", "veneto"),
        "PA": ("palermo", "sicilia"), "PR": ("parma", "emilia-romagna"), "PV": ("pavia", "lombardia"),
        "PG": ("perugia", "umbria"), "PU": ("pesaro-e-urbino", "marche"), "PE": ("pescara", "abruzzo"),
        "PC": ("piacenza", "emilia-romagna"), "PI": ("pisa", "toscana"), "PT": ("pistoia", "toscana"),
        "PN": ("pordenone", "friuli-venezia-giulia"), "PZ": ("potenza", "basilicata"), "PO": ("prato", "toscana"),
        "RG": ("ragusa", "sicilia"), "RA": ("ravenna", "emilia-romagna"), "RC": ("reggio-calabria", "calabria"),
        "RE": ("reggio-emilia", "emilia-romagna"), "RI": ("rieti", "lazio"), "RN": ("rimini", "emilia-romagna"),
        "RM": ("roma", "lazio"), "RO": ("rovigo", "veneto"), "SA": ("salerno", "campania"),
        "SS": ("sassari", "sardegna"), "SV": ("savona", "liguria"), "SI": ("siena", "toscana"),
        "SR": ("siracusa", "sicilia"), "SO": ("sondrio", "lombardia"), "SU": ("sud-sardegna", "sardegna"),
        "TA": ("taranto", "puglia"), "TE": ("teramo", "abruzzo"), "TR": ("terni", "umbria"),
        "TO": ("torino", "piemonte"), "TP": ("trapani", "sicilia"), "TN": ("trento", "trentino-alto-adige"),
        "TV": ("treviso", "veneto"), "TS": ("trieste", "friuli-venezia-giulia"), "UD": ("udine", "friuli-venezia-giulia"),
        "VA": ("varese", "lombardia"), "VE": ("venezia", "veneto"), "VB": ("verbano-cusio-ossola", "piemonte"),
        "VC": ("vercelli", "piemonte"), "VR": ("verona", "veneto"), "VV": ("vibo-valentia", "calabria"),
        "VI": ("vicenza", "veneto"), "VT": ("viterbo", "lazio"),
    }
    COMUNI_URL = "https://www.astegiudiziarie.it/assets/json/comuniIstat.json"
    _comuni_cache: Optional[dict] = None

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
            with urllib.request.urlopen(self.COMUNI_URL, timeout=10) as resp:
                data = js.loads(resp.read().decode("utf-8"))
                if isinstance(data, list) and data and "c" in data[0]:
                    self._comuni_cache = {item["c"].strip().lower(): item["p"] for item in data if "c" in item and "p" in item}
                    return
            self._comuni_cache = {}
        except Exception as exc:
            logger.debug(f"Could not load comuni cache: {exc}")
            self._comuni_cache = {}

    def build_search_url(self, config: AppConfig, page: int = 1) -> str:
        city = config.city.strip()
        city_slug = urllib.parse.quote(city.lower().replace(" ", "-"))
        prov_code = self._lookup_provincia(city)
        if prov_code and prov_code in self.PROV_MAP:
            reg_slug = self.PROV_MAP[prov_code][1]
            base = f"{self.base_url}/it/it/proprieta/res/vendita/immobili/{reg_slug}/{city_slug}"
        else:
            # Fallback to lombardia/busto-arsizio for Busto, or just use city slug with lombardia
            # Try to infer region from city via prov map, else default to lombardia for Busto case
            base = f"{self.base_url}/it/it/proprieta/res/vendita/immobili/lombardia/{city_slug}"
        if page > 1:
            # Site uses ?page={page_idx} 0-indexed? For now use ?page={page}
            base += f"?page={page-1}"
        # Price filters could be added as query, but site filters via initialFilters, not URL
        # We keep them for logging
        params = []
        if config.min_price is not None:
            params.append(f"priceMin={config.min_price}")
        if config.max_price is not None:
            params.append(f"priceMax={config.max_price}")
        if params:
            base += ("&" if "?" in base else "?") + "&".join(params)
        return base

    def get_total_count(self, html: str) -> Optional[int]:
        try:
            # Try __NEXT_DATA__ first
            import re, json as js
            m = re.search(r'id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.DOTALL)
            if m:
                try:
                    data = js.loads(m.group(1))
                    # searchModule
                    total = data.get("props", {}).get("pageProps", {}).get("searchModule", {}).get("initialSearchResults", {}).get("listingsTotal")
                    if total is not None:
                        return int(total)
                    # dehydratedState
                    ds = data.get("props", {}).get("pageProps", {}).get("dehydratedState", {}).get("queries", [])
                    for q in ds:
                        d = q.get("state", {}).get("data", {})
                        if isinstance(d, dict) and "listingsTotal" in d:
                            return int(d["listingsTotal"])
                except:
                    pass
            soup = BeautifulSoup(html, "lxml")
            # H1 like "Case in vendita in Busto Arsizio – 97 risultati"
            for tag in soup.find_all(["h1", "h2"]):
                txt = tag.get_text(separator=" ", strip=True)
                m2 = re.search(r"(\d+)\s+risultati", txt, re.I)
                if m2:
                    return int(m2.group(1).replace(".", "").replace(",", ""))
            m3 = re.search(r"(\d+)\s+risultati", html, re.I)
            if m3:
                return int(m3.group(1).replace(".", "").replace(",", ""))
        except:
            pass
        return None

    def _listing_to_listing(self, raw: dict, base_url: str | None = None) -> Optional[Listing]:
        try:
            lst = raw.get("listing", raw)
            lid = lst.get("id")
            url = f"{self.base_url}/it/it/exposes/{lid}" if lid else (raw.get("url") or self.base_url)
            # Location: use addressComponents
            comps = lst.get("addressComponents", [])
            # Find locality, region
            loc_parts = []
            for comp in comps:
                if comp.get("placeType") == "locality":
                    loc_parts.append(comp.get("text"))
                elif comp.get("placeType") == "administrative_area_level_1":
                    # region
                    pass
            # Fallback to profile title or address
            location = ""
            if loc_parts:
                # Use locality + region
                # Find region
                region = next((c["text"] for c in comps if c.get("placeType") == "administrative_area_level_1"), "")
                if loc_parts[0] and region:
                    location = f"{loc_parts[0]}, {region}, Italia"
                else:
                    location = loc_parts[0]
            if not location:
                # Try to get from profile title
                profile = lst.get("profile", {})
                location = profile.get("title", "")[:80] or lst.get("displayId", "")
            if not location:
                location = "N/A"
            # Price
            price = None
            base_price = lst.get("basePrice", {}) or lst.get("price", {})
            if isinstance(base_price, dict):
                sp = base_price.get("salesPrice", {})
                if isinstance(sp, dict):
                    price = sp.get("min") or sp.get("max")
                elif isinstance(sp, (int, float)):
                    price = sp
            if price is None:
                price = lst.get("price", {}).get("salesPrice", {}).get("min") if isinstance(lst.get("price"), dict) else None
            try:
                price = int(price) if price is not None else None
            except:
                price = None
            # Surface
            area = lst.get("area", {})
            surface = None
            # Prefer livingSurface, then totalSurface
            for key in ["livingSurface", "totalSurface", "plotSurface"]:
                val = area.get(key, {}) if isinstance(area, dict) else {}
                if isinstance(val, dict):
                    v = val.get("min") or val.get("max")
                    if v:
                        surface = float(v)
                        break
            if surface is None:
                surface = self._extract_surface(lst.get("profile", {}).get("title", "") + " " + json.dumps(lst.get("area", {})))

            # House type
            prop_type = lst.get("propertyType", "") or lst.get("businessArea", "")
            house_type = HouseType.from_raw(prop_type + " " + lst.get("profile", {}).get("title", "")[:50])

            return Listing(
                location=location,
                source_site=self.source_name,
                listing_url=url,
                price_eur=price,
                surface_sqm=surface,
                energy_class=None,
                house_type=house_type,
            )
        except ValueError:
            raise
        except Exception as exc:
            logger.debug(f"engelvoelkers convert error: {exc}")
            return None

    def parse_html(self, html: str, base_url: str | None = None) -> List[Listing]:
        base = base_url or self.base_url
        soup = BeautifulSoup(html, "lxml")
        listings: List[Listing] = []

        # Try __NEXT_DATA__ first
        try:
            import re, json as js
            m = re.search(r'id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.DOTALL)
            if m:
                data = js.loads(m.group(1))
                # Try searchModule
                sm = data.get("props", {}).get("pageProps", {}).get("searchModule", {}).get("initialSearchResults", {})
                if sm and isinstance(sm.get("listings"), list):
                    for raw in sm["listings"]:
                        lst = self._listing_to_listing(raw, base)
                        if lst:
                            listings.append(lst)
                    if listings:
                        return listings
                # Try dehydratedState
                ds = data.get("props", {}).get("pageProps", {}).get("dehydratedState", {}).get("queries", [])
                for q in ds:
                    d = q.get("state", {}).get("data", {})
                    if isinstance(d, dict) and isinstance(d.get("listings"), list):
                        for raw in d["listings"]:
                            lst = self._listing_to_listing(raw, base)
                            if lst:
                                listings.append(lst)
                        if listings:
                            return listings
        except Exception as exc:
            logger.debug(f"NEXT_DATA parse failed: {exc}")

        # Fallback HTML: article[data-testid*="result-card"]
        cards = soup.select("article[data-testid*='result-card']")
        if not cards:
            cards = soup.select("article")
        seen = set()
        for card in cards:
            try:
                # Link
                a = card.find("a", href=re.compile(r"/exposes/"))
                href = a.get("href") if a else None
                if not href:
                    # Try any <a> with exposes
                    a2 = card.find("a", href=True)
                    href = a2.get("href") if a2 else None
                if not href:
                    continue
                url = self._abs_url(href, base)
                if not url or url in seen:
                    continue
                seen.add(url)
                txt = card.get_text(separator=" ", strip=True)
                # Location: look for pattern like "Fagnano Olona, Lombardia, Italia"
                loc = ""
                # Try to find locality in card
                m_loc = re.search(r"[A-Za-z\s]+\,\s*Lombardia", txt)
                if m_loc:
                    loc = m_loc.group(0)
                else:
                    # Fallback to first addressComponents like locality
                    loc_el = card.select_one("[data-testid*='address'], .address")
                    loc = self._clean_text(loc_el) if loc_el else txt[:80].split("€")[0][-80:]
                if not loc or len(loc) < 5:
                    loc = txt[:80]
                # Price
                price_text = ""
                # Look for € in card
                m_price = re.search(r"[\d\.\,]+\s*€", txt)
                if m_price:
                    price_text = m_price.group(0)
                price = self._extract_price(price_text) if price_text else self._extract_price(txt)
                surface = self._extract_surface(txt)
                # Try to find surface like "~212 m²" or "1056 m²"
                m_surf = re.search(r"~\s*(\d+(?:[\.,]\d+)?)\s*m²", txt)
                if m_surf:
                    try:
                        surface = float(m_surf.group(1).replace(",", "."))
                    except:
                        pass
                house_type = HouseType.from_raw(txt[:100])
                listings.append(Listing(location=loc, source_site=self.source_name, listing_url=url, price_eur=price, surface_sqm=surface, energy_class=None, house_type=house_type))
            except ValueError:
                continue
            except Exception as exc:
                logger.debug(f"engelvoelkers card error: {exc}")
                continue
        return listings
