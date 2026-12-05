"""
adapters/idealista.py — Adapter for idealista.it

Strong anti-bot protections (Cloudflare/DataDome) — relies on headless browser
and CAPTCHA handling (TRD §5.2 risk note).  No proxy fallback per stakeholder
decision; if reliably blocked, adapter is skipped.
"""

from __future__ import annotations

import logging
import urllib.parse
from typing import List

from bs4 import BeautifulSoup

from housefinder.adapters.base import BaseAdapter
from housefinder.config import AppConfig
from housefinder.models import HouseType, Listing

logger = logging.getLogger("housefinder.adapters.idealista")


class IdealistaAdapter(BaseAdapter):
    """Scraper for www.idealista.it"""

    source_name = "idealista.it"
    base_url = "https://www.idealista.it"
    # Cloudflare/DataDome: keep the window visible (user request 2026-12-03).
    headless = False
    max_pages = 100  # was 4, now 100 to scrape all pages per user request; stops early on empty page

    def build_search_url(self, config: AppConfig, page: int = 1) -> str:
        # Per user 2026-09-01: idealista path is /cerca/vendita-case/<city_name>/
        # where city_name is lowercase and whitespaces replaced by underscores
        # e.g. "Busto Arsizio" -> "busto_arsizio", "Milano" -> "milano"
        # Price filtering is done AFTER scraping (filter later), so URL never
        # carries price params — avoids wrong `priceMax` param that doesn't work.
        # Pagination per user 2026-09-01: append `lista-{n}.htm` for page>1
        # e.g. page 1: /cerca/vendita-case/busto_arsizio/
        #      page 2: /cerca/vendita-case/busto_arsizio/lista-2.htm
        city_slug = config.city.strip().lower().replace(" ", "_")
        city_slug = urllib.parse.quote(city_slug, safe="_")
        # Only pagination in URL; price filtered later in Python (filtering.py) — Rev.2: no radius/geocoding
        if page > 1:
            return f"{self.base_url}/cerca/vendita-case/{city_slug}/lista-{page}.htm"
        return f"{self.base_url}/cerca/vendita-case/{city_slug}/"

    def detect_captcha(self, html: str) -> bool:
        # Avoid false positive when listings are visible — idealista normal page
        # contains `datadome`/`cloudflare` script but still shows 30+ listings.
        # If we see listings, never flag as CAPTCHA (your Busto sample: 36 cards).
        lower = html.lower()
        if "data-element-id" in lower or "article" in lower and "item" in lower:
            if "€" in html or 'class="item-price' in lower or 'item-link' in lower:
                # Has listings → not a captcha, even if script markers present
                # Only flag if challenge selectors are present without listings
                if 'data-element-id' in lower and 'item-price' in lower:
                    return False
        markers = ["captcha", "verifica", "cloudflare", "datadome", "idealista ti chiede di verificare"]
        if any(m in lower for m in markers):
            # Require no listings to avoid false positive on normal page
            if "data-element-id" in lower or 'class="item ' in lower:
                return False
            return True
        return super().detect_captcha(html)

    def get_total_count(self, html: str) -> int | None:
        """
        Extract Numero Annunci (total listings) from idealista HTML.

        Idealista shows total in H1 like "1.506 case in vendita..." or
        "883 vendite..." — the number is inside <span id="h1-container__text">
        or <h1>.  Handles Italian thousands dot (1.506 → 1506).
        Used to calculate needed pages: e.g. 40 total, 30 per page → 2 pages.
        """
        try:
            from bs4 import BeautifulSoup
            import re

            soup = BeautifulSoup(html, "lxml")
            # Try H1 container first (most reliable)
            h1 = soup.select_one("#h1-container__text, h1")
            text = ""
            if h1:
                text = h1.get_text(separator=" ", strip=True)
            if not text or not re.search(r"\d", text):
                # Fallback: look for any text containing "case in vendita" or similar
                # Search whole page for pattern like "1.506" + "case"
                m = re.search(r"(\d{1,3}(?:\.\d{3})*)\s+case", html)
                if m:
                    text = m.group(0)
                else:
                    return None
            # Extract first number like 1.506 or 883
            m = re.search(r"(\d{1,3}(?:\.\d{3})*|\d+)", text)
            if m:
                num_str = m.group(1).replace(".", "").replace(",", "")
                return int(num_str)
        except Exception:
            pass
        return None

    def parse_html(self, html: str, base_url: str | None = None) -> List[Listing]:
        base = base_url or self.base_url
        soup = BeautifulSoup(html, "lxml")
        listings: List[Listing] = []

        # idealista cards: article.item or div.item
        cards = soup.select("article.item, div.item, .property-card, .listing-card")
        if not cards:
            cards = soup.select("[data-testid='listing'], .items .item")

        for card in cards:
            try:
                # Prioritize item-link over generic href to avoid picking logo link
                link_el = card.select_one("a.item-link")
                if not link_el:
                    link_el = card.select_one('a[href*="/immobile/"]')
                if not link_el:
                    link_el = card.select_one('a[href*="/case/"]')
                if not link_el:
                    link_el = card.select_one("a[href]")
                href = link_el.get("href") if link_el else None  # type: ignore
                url = self._abs_url(href, base)  # type: ignore
                if not url or url == base:
                    continue
                # Only accept listing URLs (avoid agency /pro/ links)
                if "/immobile/" not in url and "/case/" not in url and "idealista.it" not in url:
                    continue

                loc_el = card.select_one(".item-location, .item-address, [data-testid='address']")
                location = self._clean_text(loc_el) if loc_el else ""
                if not location:
                    title_el = card.select_one(".item-title, h2, .item-link")
                    location = self._clean_text(title_el) if title_el else ""
                if not location:
                    continue

                price_el = card.select_one(".item-price, .price, [data-testid='price']")
                price_text = self._clean_text(price_el) if price_el else ""
                if not price_text:
                    for el in card.select("*"):
                        t = self._clean_text(el)
                        if "€" in t:
                            price_text = t
                            break
                price = self._extract_price(price_text) if price_text else None

                surface = self._extract_surface(card.get_text(separator=" ", strip=True))
                energy = self._extract_energy_class(card.get_text(separator=" ", strip=True))

                type_el = card.select_one(".item-detail, .item-category")
                type_text = self._clean_text(type_el) if type_el else card.get_text(separator=" ", strip=True)[:200]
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
                logger.debug("Parse error idealista.it: %s", exc)
                continue

        return listings
