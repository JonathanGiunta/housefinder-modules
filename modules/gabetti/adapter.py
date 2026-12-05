"""
adapters/gabetti.py — Adapter for gabetti.it

Target: https://www.gabetti.it/vendita/{city_slug}
e.g. https://www.gabetti.it/vendita/busto-arsizio, https://www.gabetti.it/vendita/legnano

The search page is a Next.js app.  The first page (and every paginated page)
embeds the real result set in a `self.__next_f.push(...)` payload as
`"initialData":[{...}]`, together with `pageSize`, `totalCount` and
`totalPages`.  That payload is the most reliable source: it contains clean
`address`, `city` (already including the province), `price`, `type`,
`typeSlug`, `citySlug`, `squareMeters`, etc.

The adapter falls back to parsing the rendered property cards if the JSON
payload is missing or changes shape.  Both paths deduplicate by resolved URL
(previously the fallback compared a relative href against absolute URLs, so
every listing on a page was emitted twice).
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

logger = logging.getLogger("housefinder.adapters.gabetti")


# Words that may prefix the card title, e.g. "Villa in Viale Sabotino 252, ...".
_TITLE_PREFIX_RE = re.compile(
    r"^(?:Appartamento|Attico|Mansarda|Villa|Villetta|Casa|Rustico|Casale|"
    r"Negozio|Ufficio|Magazzino|Capannone|Terreno|Duplex|Loft|Monolocale|"
    r"Bilocale|Trilocale|Quadrilocale|Porzione|Stabile|Immobile)\s+"
    r"(?:in|a|di|per)\s+",
    re.IGNORECASE,
)

_STREET_RE = re.compile(
    r"(?:Via|Viale|Piazza|Piazzale|Corso|Largo|Vicolo|Strada|Str\.|Corte|"
    r"Località|Localita)\s+[^,;]+",
    re.IGNORECASE,
)


class GabettiAdapter(BaseAdapter):
    source_name = "gabetti.it"
    base_url = "https://www.gabetti.it"
    max_pages = 100

    # ------------------------------------------------------------------
    # URL building
    # ------------------------------------------------------------------
    def build_search_url(self, config: AppConfig, page: int = 1) -> str:
        city_slug = urllib.parse.quote(
            config.city.strip().lower().replace(" ", "-")
        )
        base = f"{self.base_url}/vendita/{city_slug}"
        if page > 1:
            base += f"?page={page}"
        return base

    # ------------------------------------------------------------------
    # Total count (Numero Annunci)
    # ------------------------------------------------------------------
    def get_total_count(self, html: str) -> Optional[int]:
        """Read `totalCount` from the embedded Next.js payload."""
        try:
            m = re.search(r"totalCount[^0-9]{0,12}(\d+)", html)
            if m:
                return int(m.group(1))

            soup = BeautifulSoup(html, "lxml")
            text = soup.get_text(separator=" ", strip=True)
            m = re.search(r"(\d+)\s+(?:risultati|immobili|annunci)", text, re.I)
            if m:
                return int(m.group(1).replace(".", ""))
        except Exception as exc:
            logger.debug("get_total_count failed: %s", exc)
        return None

    # ------------------------------------------------------------------
    # Next.js payload extraction
    # ------------------------------------------------------------------
    @staticmethod
    def _extract_initial_data(html: str) -> List[dict]:
        """
        Extract the `initialData` array from the Next.js flight payload.

        The HTML stores JSON inside a JavaScript string, so quotes are
        escaped as `\\"`.  We locate the opening bracket and let
        `json.JSONDecoder.raw_decode` handle the rest (including `\\uXXXX`
        escapes), which is robust against nested arrays/objects.
        """
        for key in ('initialData\\":[', 'initialData":[', '\\"initialData\\":['):
            i = html.find(key)
            if i < 0:
                continue
            start = i + len(key) - 1  # position of '['
            chunk = html[start:]
            # Unescape only the JS quote escaping; JSON handles \uXXXX itself.
            for candidate in (chunk.replace('\\"', '"'), chunk):
                try:
                    data, _ = json.JSONDecoder().raw_decode(candidate)
                except (json.JSONDecodeError, ValueError):
                    continue
                if isinstance(data, list):
                    return [item for item in data if isinstance(item, dict)]
        return []

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _as_int(value) -> Optional[int]:
        if value is None:
            return None
        if isinstance(value, (int, float)):
            return int(value)
        text = str(value).replace(".", "").replace(",", "").strip()
        try:
            return int(float(text))
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _as_float(value) -> Optional[float]:
        if value is None:
            return None
        if isinstance(value, (int, float)):
            return float(value)
        text = str(value).replace(".", "").replace(",", ".").strip()
        try:
            return float(text)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _clean_location(raw: str) -> str:
        text = re.sub(r"\s+", " ", (raw or "").replace("\xa0", " ")).strip()
        text = _TITLE_PREFIX_RE.sub("", text).strip()
        # Keep the part up to the price/surface if the whole card text leaked in.
        text = re.split(r"\s+\d{2,3}(?:\.\d{3})*\s*€", text)[0].strip()
        return text.strip(" ,;")

    @classmethod
    def _build_location(cls, item: dict) -> str:
        address = str(item.get("address") or "").strip()
        city = str(item.get("city") or "").strip()
        if address and city:
            return f"{address}, {city}"
        return address or city

    def _listing_from_item(self, item: dict) -> Optional[Listing]:
        listing_id = item.get("id")
        if not listing_id:
            return None

        city_slug = str(item.get("citySlug") or "").strip()
        type_slug = str(item.get("typeSlug") or "").strip()
        if not city_slug:
            return None
        if not type_slug:
            type_slug = re.sub(r"[^a-z0-9]+", "-", str(item.get("type") or "immobile").lower()).strip("-")

        location = self._build_location(item)
        if not location:
            return None

        return Listing(
            location=location,
            source_site=self.source_name,
            listing_url=f"{self.base_url}/vendita/{city_slug}/{type_slug}/{listing_id}",
            price_eur=self._as_int(item.get("price")),
            surface_sqm=self._as_float(item.get("squareMeters")),
            energy_class=None,
            house_type=HouseType.from_raw(item.get("type")),
        )

    # ------------------------------------------------------------------
    # Parsing
    # ------------------------------------------------------------------
    def parse_html(self, html: str, base_url: str | None = None) -> List[Listing]:
        base = base_url or self.base_url
        listings: List[Listing] = []
        seen_urls: set[str] = set()

        # 1) Preferred path: embedded initialData JSON.
        for item in self._extract_initial_data(html):
            try:
                listing = self._listing_from_item(item)
            except Exception as exc:
                logger.debug("initialData item skipped: %s", exc)
                continue
            if listing is None or listing.listing_url in seen_urls:
                continue
            seen_urls.add(listing.listing_url)
            listings.append(listing)
        if listings:
            return listings

        # 2) Fallback: rendered property cards.
        soup = BeautifulSoup(html, "lxml")
        links = soup.find_all("a", href=re.compile(r"/vendita/[^/]+/[^/]+/\d+"))
        for a in links:
            try:
                url = self._abs_url(a.get("href"), base)
                if not url or "/vendita/" not in url or url in seen_urls:
                    continue

                # Walk up to the card container (one that contains a price).
                card = a
                for _ in range(6):
                    parent = card.find_parent("div")
                    if parent is None or parent.name == "body":
                        break
                    card = parent
                    if "€" in card.get_text(separator=" ", strip=True):
                        break

                card_text = card.get_text(separator=" ", strip=True)
                title_el = card.find("p")
                title = self._clean_text(title_el) if title_el else ""
                location = self._clean_location(title) or self._clean_location(card_text)
                if not location:
                    continue

                price_el = card.select_one("div.t-body-big, h5, .price")
                price_text = self._clean_text(price_el) if price_el else ""
                price = self._extract_price(price_text) or self._extract_price(card_text)
                surface = self._extract_surface(card_text)
                house_type = HouseType.from_raw(title or card_text[:120])

                seen_urls.add(url)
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
                logger.debug("Gabetti card parse error: %s", exc)
                continue

        return listings
