"""
adapters/tecnorete.py — Adapter for tecnorete.it

Site notes (2026-12-05):
    - Current layout renders listings as Vue custom elements:
      <estate-card :estate='{"detail_url": "...", "price": "€ 339.000",
      "surface": "218 Mq", "subtitle": "Busto Arsizio, Via ...", ...}'>
      and the result count as
      <template slot="estates-list-heading"><strong>18</strong> immobili</template>.
      Both are parsed directly (the old <div class="estate-card"> markup is
      kept as a fallback for older saved pages).
    - URL: https://www.tecnorete.it/annunci/immobili/lombardia/varese/busto-arsizio.html
      Pattern: /annunci/immobili/{regione}/{provincia}/{comune}.html
      Pagination: /pag-N path suffix, e.g. .../busto-arsizio.html/pag-2
    - Verified 2026-12-05: Busto Arsizio -> 18 immobili (15 on page 1, 3 on page 2).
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

logger = logging.getLogger("housefinder.adapters.tecnorete")


class TecnoreteAdapter(BaseAdapter):
    source_name = "tecnorete.it"
    base_url = "https://www.tecnorete.it"
    max_pages = 100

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
        prov_code = self._lookup_provincia(config.city.strip())
        if prov_code and prov_code in self.PROV_MAP:
            prov_slug, reg_slug = self.PROV_MAP[prov_code]
            base = f"{self.base_url}/annunci/immobili/{reg_slug}/{prov_slug}/{city_slug}.html"
        else:
            # Fallback to old pattern for Busto
            base = f"{self.base_url}/annunci/immobili/lombardia/varese/{city_slug}.html"
        if page > 1:
            # Tecnorete pagination is a path suffix: <listing>.html/pag-2
            # (confirmed in output/debug_tecnorete.it_page_1.html).
            # ?page=N is ignored by the site and returns page 1 again.
            base += f"/pag-{page}"
        return base

    def get_total_count(self, html: str) -> Optional[int]:
        try:
            soup = BeautifulSoup(html, "lxml")
            # New layout (2026-12): the count lives inside a Vue template,
            # which soup.get_text() skips.  Read that element explicitly.
            heading = soup.select_one('template[slot="estates-list-heading"]')
            if heading:
                m0 = re.search(
                    r"(\d+)\s+immobili",
                    heading.get_text(" ", strip=True),
                    re.I,
                )
                if m0:
                    return int(m0.group(1))
            # Try estates-count
            cnt = soup.select_one("div.estates-count")
            if cnt:
                txt = cnt.get_text(separator=" ", strip=True)
                m = re.search(r"(\d+)\s+immobili", txt, re.I)
                if m:
                    return int(m.group(1))
            text = soup.get_text(separator=" ", strip=True)
            m2 = re.search(r"(\d+)\s+immobili", text, re.I)
            if m2:
                return int(m2.group(1))
            m3 = re.search(r"(\d+)\s+risultati", text, re.I)
            if m3:
                return int(m3.group(1))
        except:
            pass
        return None

    def parse_html(self, html: str, base_url: str | None = None) -> List[Listing]:
        base = base_url or self.base_url
        soup = BeautifulSoup(html, "lxml")
        listings: List[Listing] = []
        seen: set[str] = set()

        # New layout (2026-12): each listing is a custom Vue element
        #   <estate-card :estate='{"detail_url": "...", "price": "€ 339.000",
        #                          "surface": "218 Mq", "subtitle": "...",
        #                          "title": "...", "rooms": "3 locali", ...}'>
        # The full payload is inside the attribute, so parse it directly.
        # This replaced the old <div class="estate-card"> markup.
        for tag in soup.find_all("estate-card"):
            raw = tag.get(":estate") or tag.get("estate")
            if not raw:
                continue
            try:
                data = json.loads(raw)
            except (TypeError, ValueError):
                continue
            if not isinstance(data, dict):
                continue

            url = self._abs_url(str(data.get("detail_url") or ""), base)
            if not url or "/vendita/" not in url or url in seen:
                continue
            seen.add(url)

            title = str(data.get("title") or "").strip()
            subtitle = re.sub(r"\s+", " ", str(data.get("subtitle") or "")).strip(" ,;")
            location = subtitle or title
            if not location:
                continue

            price = self._extract_price(str(data.get("price") or ""))
            surface = self._extract_surface(str(data.get("surface") or ""))
            house_type = HouseType.from_raw(title) or HouseType.from_raw(
                str(data.get("rooms") or "")
            )

            listings.append(
                Listing(
                    location=location,
                    source_site=self.source_name,
                    listing_url=url,
                    price_eur=price,
                    surface_sqm=surface,
                    energy_class=None,
                    house_type=house_type,
                )
            )

        if listings:
            return listings

        # Legacy layout (kept for older saved pages / fixtures):
        # Tecnorete: each listing is <div class="estate-card"> containing
        #   h3.estate-card-title          -> "Trilocale in vendita"
        #   h4.estate-card-subtitle       -> "Legnano, Via eritrea"
        #   .estate-card-current-price    -> "€ 200.000"
        #   .estate-card-surface          -> "101 Mq"
        cards = soup.select("div.estate-card")
        if not cards:
            cards = soup.select("div.annuncio, article, div.property-item")

        for card in cards:
            try:
                a = card.find("a", href=re.compile(r"/vendita/"))
                if not a:
                    a = card.find("a", href=True)
                href = a.get("href") if a else None
                if not href:
                    continue
                url = self._abs_url(href, base)
                if not url or "/vendita/" not in url or url in seen:
                    continue
                seen.add(url)

                title = self._clean_text(card.select_one("h3.estate-card-title"))
                subtitle = self._clean_text(card.select_one("h4.estate-card-subtitle"))
                card_text = card.get_text(separator=" ", strip=True)
                card_text = re.sub(
                    r"top\s*Visita\s*3D|Visita\s*3D|Previous\s*slide\s*Next\s*slide\s*\d+\s*/\s*\d+\s*",
                    "",
                    card_text,
                    flags=re.I,
                ).strip()

                # Location: prefer the dedicated subtitle ("Legnano, Via eritrea").
                location = re.sub(r"\s+", " ", subtitle).strip(" ,;")
                if not location:
                    m = re.search(
                        r"([A-Z][A-Za-zÀ-ÿ' ]+),\s*"
                        r"((?:Via|Viale|Piazza|Piazzale|Corso|Largo|Vicolo|Strada|Str\.|Corte|Località|Localita)\s+[^,]+)",
                        card_text,
                    )
                    if m:
                        location = f"{m.group(1).strip()}, {m.group(2).strip()}"
                if not location:
                    m = re.search(
                        r"(?:Via|Viale|Corte|Str\.|Piazza|Piazzale|Corso|Largo|Vicolo|Strada)\s+"
                        r"[A-Za-z0-9\s\.,\-']+?(?=\s*\d+\s*locali|\s*\d+\s*Mq|\s*$)",
                        card_text,
                        re.I,
                    )
                    if m:
                        location = m.group(0).strip(" ,;")
                if not location:
                    location = card_text[:80].strip()
                if not location:
                    continue

                price_text = self._clean_text(
                    card.select_one(".estate-card-current-price")
                )
                price = self._extract_price(price_text) or self._extract_price(card_text)

                surface_text = self._clean_text(card.select_one(".estate-card-surface"))
                surface = self._extract_surface(surface_text) or self._extract_surface(card_text)

                house_type = HouseType.from_raw(title) or HouseType.from_raw(card_text[:150])

                listings.append(
                    Listing(
                        location=location,
                        source_site=self.source_name,
                        listing_url=url,
                        price_eur=price,
                        surface_sqm=surface,
                        energy_class=None,
                        house_type=house_type,
                    )
                )
            except ValueError:
                continue
            except Exception as exc:
                logger.debug(f"Parse error tecnorete: {exc}")
                continue

        return listings
