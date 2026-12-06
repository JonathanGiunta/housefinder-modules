"""
adapters/casa.py — Adapter for casa.it
"""

from __future__ import annotations

import logging
import re
import urllib.parse
from typing import List

from bs4 import BeautifulSoup

from housefinder.adapters.base import BaseAdapter
from housefinder.config import AppConfig
from housefinder.models import HouseType, Listing

logger = logging.getLogger("housefinder.adapters.casa")


class CasaAdapter(BaseAdapter):
    """Scraper for www.casa.it"""

    source_name = "casa.it"
    base_url = "https://www.casa.it"
    # DataDome CAPTCHA: keep the window visible (user request 2026-12-03).
    headless = False
    # HTML sample shows 859 listings, paginator 1-9 with "Successiva" — at 20 per page ≈ 43 pages.
    # Previous max_pages=5 only scraped 5/43.  Set high and stop on empty page / no next link.
    max_pages = 100

    def detect_captcha(self, html: str) -> bool:
        """
        Casa-specific CAPTCHA check — avoids false positive when listings
        are visible.  Normal casa.it pages contain `datadome` script but
        still show `csaSrpcard`/`casa-property` listings; base check now
        handles this, but we add extra guard: if we see listings, never
        flag as CAPTCHA even if markers present.  User reported seeing
        listings but program said captcha — this was the bug.
        """
        lower = html.lower()
        # Two DataDome challenge layouts seen on casa.it (2026-12):
        # 1) Visible copy "Ci assicuriamo di dialogare con te e non con un
        #    robot." next to a CAPTCHA widget.
        # 2) An iframe-only page (title="DataDome CAPTCHA",
        #    geo.captcha-delivery.com) with no visible text; it used to be
        #    misclassified as a blank page and reloaded.
        # Whitespace is normalised because the sentence can wrap in the DOM.
        compact = re.sub(r"\s+", " ", lower)
        if (
            "assicuriamo di dialogare con te" in compact
            or "non con un robot" in compact
        ):
            return True
        if "captcha-delivery.com" in lower or "datadome captcha" in lower:
            return True
        # New casa.it uses csaSrpcard__cnt-card (Busto Arsizio sample 2026-09-01)
        if "csasrpcard" in lower or "casa-property" in lower or "srp-card" in lower or "property__price" in lower:
            if "€" in html or "price" in lower or "csasrpcard__det__feats--price" in lower:
                return False
        # Fall back to strict base check
        return super().detect_captcha(html)

    def get_total_count(self, html: str) -> int | None:
        """
        Extract Numero Annunci (total listings) from casa.it HTML.

        Casa shows total in H1 like `859` via `data-count="859 "` and
        `aria-label="859 Case economiche in vendita..."` or `1.506`.
        Handles Italian thousands dot (1.506 → 1506).
        Used to calculate needed pages: e.g. 40 total, 30 per page → 2 pages.
        """
        try:
            from bs4 import BeautifulSoup
            import re

            soup = BeautifulSoup(html, "lxml")
            h1 = soup.select_one("h1.srp-hdr__h1")
            if h1 is not None:
                # Prefer data-count attribute (most reliable)
                dc = h1.get("data-count")
                if dc:
                    num_str = dc.strip().replace(".", "").replace(",", "").strip()
                    if num_str.isdigit():
                        return int(num_str)
                # Fallback: aria-label
                aria = h1.get("aria-label", "")
                if aria:
                    m = re.search(r"(\d{1,3}(?:\.\d{3})*|\d+)", aria)
                    if m:
                        return int(m.group(1).replace(".", "").replace(",", ""))
                # Fallback: visible text
                txt = h1.get_text(separator=" ", strip=True)
                m = re.search(r"(\d{1,3}(?:\.\d{3})*|\d+)", txt)
                if m:
                    return int(m.group(1).replace(".", "").replace(",", ""))
            # Fallback: search whole page for "X case" pattern near H1
            m = re.search(r"(\d{1,3}(?:\.\d{3})*)\s+case", html, re.IGNORECASE)
            if m:
                return int(m.group(1).replace(".", ""))
        except Exception:
            pass
        return None

    def build_search_url(self, config: AppConfig, page: int = 1) -> str:
        city_slug = urllib.parse.quote(config.city.strip().lower().replace(" ", "-"))
        # casa.it pattern: /vendita/residenziale/<city>/?priceMin=...&priceMax=...
        params = []
        if config.min_price is not None:
            params.append(f"priceMin={config.min_price}")
        if config.max_price is not None:
            params.append(f"priceMax={config.max_price}")
        params.append("sort=relevance")
        if page > 1:
            params.append(f"page={page}")
        query = "&".join(params)
        return f"{self.base_url}/vendita/residenziale/{city_slug}/?{query}"

    def parse_html(self, html: str, base_url: str | None = None) -> List[Listing]:
        base = base_url or self.base_url
        soup = BeautifulSoup(html, "lxml")
        listings: List[Listing] = []

        # New casa.it uses <div role="article" class="csaSrpcard__cnt-card"> (sample 2026-09-01 Busto Arsizio)
        # Keep old selectors for backwards compat with tests/fixtures.
        # Note: div.csaSrpcard is the INNER card inside the article, so we must NOT select it
        # separately or we get duplicates (each listing counted twice).
        cards = soup.select(
            'div[role="article"].csaSrpcard__cnt-card, article.casa-property, div.srp-card, div.casa-listing, .property-card'
        )
        if not cards:
            cards = soup.select("[data-testid='property-card'], .listing, .result-item, div[role='article']")
            # Filter to only those that look like listing cards (have a link to /immobili/)
            cards = [c for c in cards if c.select_one('a[href*="/immobili/"]')]

        for card in cards:
            try:
                # --- URL ---
                # New: /immobili/54176392/ ; Old: /immobile/ , /annuncio/
                link_el = card.select_one('a[href*="/immobili/"], a[href*="/immobile/"], a[href*="/annuncio/"], a[href]')
                href = link_el.get("href") if link_el else None  # type: ignore
                url = self._abs_url(href, base)  # type: ignore
                if not url or url == base or url == base + "/":
                    continue
                # Filter out non-listing links (navigation etc.) - must contain immobili
                if "/immobili/" not in url and "/immobile/" not in url and "/annuncio/" not in url:
                    # Try alternative: card may have multiple links, find the one with immobili
                    alt = card.select_one('a[href*="/immobili/"]')
                    if alt:
                        url = self._abs_url(alt.get("href"), base)  # type: ignore
                    else:
                        continue

                # --- Location ---
                # New: aria-label on the article itself is best: "Quadrilocale in Via G. Redaelli 3, Santissimi Apostoli"
                location = ""
                aria = card.get("aria-label", "")
                if aria and len(aria.strip()) > 5:
                    location = aria.strip()
                if not location:
                    # Try new structure: title + zone
                    title_el = card.select_one("p.csaSrpcard__det__title a, a.csaSrpcard__det__title--a, .csaSrpcard__det__title a")
                    zone_el = card.select_one("p.tp-s--m.c-txt--f5, .csaSrpcard__det__title + p, p.c-txt--f5")
                    title_txt = self._clean_text(title_el) if title_el else ""
                    zone_txt = self._clean_text(zone_el) if zone_el else ""
                    if title_txt and zone_txt:
                        location = f"{title_txt}, {zone_txt}"
                    elif title_txt:
                        location = title_txt
                    elif zone_txt:
                        location = zone_txt
                if not location:
                    # Fallback old selectors
                    loc_el = card.select_one(".property__location, .srp-card__location, [data-testid='location']")
                    location = self._clean_text(loc_el) if loc_el else ""
                if not location:
                    title_el = card.select_one("h2, h3, .property__title")
                    location = self._clean_text(title_el) if title_el else ""
                if not location:
                    continue
                # For Busto Arsizio, zone like "Santissimi Apostoli" is kept as is;
                # Rev.2: no geocoding, so location is stored as published (price filter only).
                # but the aria-label version already includes street.

                # --- Price ---
                # New: span.csaSrpcard__det__feats--price (e.g. "18.000" with "Asta da €")
                price_el = card.select_one("span.csaSrpcard__det__feats--price, .property__price, .srp-card__price, [data-testid='price']")
                price_text = self._clean_text(price_el) if price_el else ""
                if not price_text:
                    # Try aria-label for price
                    price_aria = card.select_one('[aria-label*="Prezzo"]')
                    if price_aria:
                        price_text = price_aria.get("aria-label", "")  # type: ignore
                    if not price_text:
                        for el in card.select("*"):
                            t = self._clean_text(el)
                            if "€" in t and any(c.isdigit() for c in t):
                                # Prefer the one with price class
                                if "price" in str(el.get("class", "")).lower() or "prezzo" in t.lower() or "asta" in t.lower():
                                    price_text = t
                                    break
                        if not price_text:
                            for el in card.select("*"):
                                t = self._clean_text(el)
                                if "€" in t:
                                    price_text = t
                                    break
                price = self._extract_price(price_text) if price_text else None

                # --- Surface & Energy ---
                # New: use aria-label for precise extraction
                surface = None
                energy = None
                # Try aria-label first for surface
                surf_el = card.select_one('[aria-label*="Superficie"]')
                if surf_el:
                    surface = self._extract_surface(surf_el.get("aria-label", ""))  # type: ignore
                if surface is None:
                    surface = self._extract_surface(card.get_text(separator=" ", strip=True))
                # Energy
                energy_el = card.select_one('[aria-label*="Classe energetica"]')
                if energy_el:
                    energy = self._extract_energy_class(energy_el.get("aria-label", ""))  # type: ignore
                if energy is None:
                    energy = self._extract_energy_class(card.get_text(separator=" ", strip=True))

                # --- House type ---
                # New: title contains type e.g. "Quadrilocale", "Trilocale", "Bilocale", "Appartamento"
                type_text = ""
                title_for_type = card.select_one("p.csaSrpcard__det__title a, a.csaSrpcard__det__title--a")
                if title_for_type:
                    type_text = self._clean_text(title_for_type)
                if not type_text:
                    type_el = card.select_one(".property__type, .srp-card__type")
                    type_text = self._clean_text(type_el) if type_el else card.get_text(separator=" ", strip=True)[:250]
                house_type = HouseType.from_raw(type_text)

                listings.append(
                    Listing(
                        location=location,
                        source_site=self.source_name,
                        listing_url=url,
                        price_eur=price,
                        surface_sqm=surface,
                        energy_class=energy,
                        house_type=house_type,
                    )
                )
            except ValueError:
                continue
            except Exception as exc:
                logger.debug("Parse error casa.it: %s", exc)
                continue

        return listings
