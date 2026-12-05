"""
adapters/topcasa.py — Adapter for topcasasrl.it

Site notes (2026-09-03):
    - URL: https://www.topcasasrl.it/immobili-citta/busto-arsizio/
      Pattern: /immobili-citta/{comune}/
      e.g. /immobili-citta/bari/ for Bari, /immobili-citta/milano/ for Milano
      Pagination: /immobili-citta/busto-arsizio/page/{n}/ (1 is base, 2..7)
      Verified: Busto has 7 pages, 6 per page => 42 total. Each page has 6 <article class="property-item">
    - Each article: <article class="property-item clearfix">
        <h4><a href="https://www.topcasasrl.it/proprieta/...">Title</a></h4>
        <h5 class="price">95.000,00€</h5>
        <span class="property-label">BUSTO ARSIZIO</span>
        <div class="property-meta"><span title="Superficie">67</span> etc.
      Price in h5.price, surface in property-meta-size, location is city from label or title.
    - Total via pagination div.pagination -> last <a> text 7 => 7*6=42, or via count of articles
"""

from __future__ import annotations

import logging
import re
import urllib.parse
from typing import List, Optional

from bs4 import BeautifulSoup

from housefinder.adapters.base import BaseAdapter
from housefinder.config import AppConfig
from housefinder.models import HouseType, Listing

logger = logging.getLogger("housefinder.adapters.topcasa")


class TopCasaAdapter(BaseAdapter):
    source_name = "topcasasrl.it"
    base_url = "https://www.topcasasrl.it"
    max_pages = 100

    # Reuse PROV_MAP for generic city handling (not strictly needed for this site, but keep)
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
    _comuni_cache = None

    def _lookup_provincia(self, city: str):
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
        city_slug = urllib.parse.quote(config.city.strip().lower().replace(" ", "-"))
        base = f"{self.base_url}/immobili-citta/{city_slug}/"
        if page > 1:
            base += f"page/{page}/"
        # Price filters are not in URL for this site, but we keep for logging
        # The site does not support ps/pe in URL, filtering is done after scraping
        return base

    def get_total_count(self, html: str) -> Optional[int]:
        try:
            soup = BeautifulSoup(html, "lxml")
            # Try pagination last page
            pag = soup.select_one("div.pagination")
            if pag:
                links = pag.find_all("a", href=True)
                max_page = 1
                for a in links:
                    txt = a.get_text(strip=True)
                    if txt.isdigit():
                        try:
                            max_page = max(max_page, int(txt))
                        except:
                            pass
                # Each page has 6
                # Count listings on first page to be precise
                per_page = len(soup.select("article.property-item"))
                if per_page == 0:
                    per_page = 6
                return max_page * per_page
            # Fallback: count articles
            arts = soup.select("article.property-item")
            if arts:
                # If pagination exists, use it, else return len
                return len(arts)
            m = re.search(r"(\d+)\s+risultati", html, re.I)
            if m:
                return int(m.group(1).replace(".", ""))
        except:
            pass
        return None

    def parse_html(self, html: str, base_url: str | None = None) -> List[Listing]:
        base = base_url or self.base_url
        soup = BeautifulSoup(html, "lxml")
        listings: List[Listing] = []

        cards = soup.select("article.property-item")
        if not cards:
            cards = soup.select("div.property-item-wrapper")

        seen = set()
        for card in cards:
            try:
                # Link
                a = card.find("a", href=re.compile(r"/proprieta/"))
                if not a:
                    a = card.find("a", href=True)
                href = a.get("href") if a else None
                if not href:
                    continue
                url = self._abs_url(href, base)
                if not url or url in seen:
                    continue
                seen.add(url)

                # Location: from h4 title or property-label
                loc = ""
                h4 = card.find("h4")
                title = self._clean_text(h4) if h4 else ""
                label = card.find("span", class_=re.compile(r"property-label"))
                label_text = self._clean_text(label) if label else ""
                if label_text:
                    loc = label_text
                elif title:
                    # Title is like "BILOCALE AMIGO" not location, need city from label
                    # Use label if available, else try to find Via in description
                    loc = label_text or title
                if not loc or len(loc) < 3:
                    # Fallback to Via in description
                    desc = card.find("p")
                    desc_text = self._clean_text(desc) if desc else ""
                    m_via = re.search(r"Via\s+[A-Za-z0-9\s\.,]+", desc_text)
                    if m_via:
                        loc = m_via.group(0)
                    else:
                        loc = title or "N/A"
                # Ensure location contains city: if loc is just "BUSTO ARSIZIO", keep it
                # The site's label is city, which is good

                # Price
                price_el = card.find("h5", class_=re.compile(r"price"))
                price_text = self._clean_text(price_el) if price_el else ""
                if not price_text:
                    # Search for € in card
                    for el in card.find_all(string=re.compile(r"€")):
                        price_text = el.strip()
                        break
                price = self._extract_price(price_text) if price_text else self._extract_price(card.get_text(separator=" ", strip=True))

                # Surface from property-meta-size
                surface = None
                meta_size = card.find("span", class_=re.compile(r"property-meta-size"))
                if meta_size:
                    surface_text = self._clean_text(meta_size)
                    # The size is like "67" (just number) with title Superficie
                    try:
                        surface = float(surface_text.replace(",", "."))
                    except:
                        surface = self._extract_surface(surface_text)
                if surface is None:
                    surface = self._extract_surface(card.get_text(separator=" ", strip=True))

                # House type from title
                house_type = HouseType.from_raw(title)

                listings.append(Listing(
                    location=loc,
                    source_site=self.source_name,
                    listing_url=url,
                    price_eur=price,
                    surface_sqm=surface,
                    energy_class=None,
                    house_type=house_type,
                ))
            except ValueError:
                continue
            except Exception as exc:
                logger.debug(f"Parse error topcasa: {exc}")
                continue

        return listings
