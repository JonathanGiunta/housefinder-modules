"""
adapters/immobiliare.py — Adapter for immobiliare.it (largest Italian portal).

Site notes (2026-09):
    - Current layout: <li class="ListItem_item__card__8WHcE" id="123..."> containing
      <div class="nd-mediaObject"> with <a class="Title_title__kPgMu" href="/annunci/123">
      and <div class="Price_price__kHY5L"> + <div class="FeatureList_item__D3KYH" aria-label="60 m²">.
      Legacy layouts (<div class="in-search-result">, <li class="nd-mediaObject">) kept for compat.
    - Search URL pattern: https://www.immobiliare.it/vendita-case/<city>/?criterio=rilevanza&pag=1
    - Total listings: "1.061 risultati per:" in div.ListingListHeader_title__mOXYa and
      __NEXT_DATA__ JSON (dehydratedState.queries[0].state.data.count / jotaiAtoms.searchInfo.resultsCount).
      25 listings per page → 43 pages for 1061 total.
    - Price, location, surface, energy class are in Title/Price/FeatureList components.

This adapter uses headless Playwright for JS-rendered content (TRD §5.2).
Parsing is isolated in parse_html so it can be tested with fixture HTML.
"""

from __future__ import annotations

import logging
import urllib.parse
from typing import List

from bs4 import BeautifulSoup

from housefinder.adapters.base import BaseAdapter
from housefinder.config import AppConfig
from housefinder.models import HouseType, Listing

logger = logging.getLogger("housefinder.adapters.immobiliare")


class ImmobiliareAdapter(BaseAdapter):
    """Scraper for www.immobiliare.it (general property portal)."""

    source_name = "immobiliare.it"
    base_url = "https://www.immobiliare.it"
    # 2026-09-02: raised from 5 to 100 (same as casa/idealista) — stops early on
    # empty page + Numero Annunci via new get_total_count below.
    max_pages = 100

    # -------------------------------------------------------------------
    # URL builder
    # -------------------------------------------------------------------
    def build_search_url(self, config: AppConfig, page: int = 1) -> str:
        """
        Build immobiliare.it search URL.

        Args:
            config: Filter config (city, price range).
            page: Page number (1-indexed).

        Returns:
            Full search URL.
        """
        city_slug = urllib.parse.quote(config.city.strip().lower().replace(" ", "-"))
        params = []
        if config.min_price is not None:
            params.append(f"prezzoMinimo={config.min_price}")
        if config.max_price is not None:
            params.append(f"prezzoMassimo={config.max_price}")
        params.append("criterio=rilevanza")
        if page > 1:
            params.append(f"pag={page}")
        query = "&".join(params)
        return f"{self.base_url}/vendita-case/{city_slug}/?{query}"

    # -------------------------------------------------------------------
    # CAPTCHA detection (site-specific override)
    # -------------------------------------------------------------------
    def detect_captcha(self, html: str) -> bool:
        # Avoid false positive when listings visible — immobiliare normal page
        # contains DataDome script but still shows nd-mediaObject / Title cards.
        lower = html.lower()
        # Current layout markers (2026-09): Title_title__, Price_price__, FeatureList, nd-mediaObject
        # Legacy markers for backwards compat
        has_listings = (
            "nd-mediaobject" in lower
            or "listitem_item__card" in lower
            or "title_title__" in lower
            or "price_price__" in lower
            or "featurelist" in lower
            or "in-search-result" in lower
            or "in-card" in lower
            or 'href="/annunci/' in lower
            or "href=\"https://www.immobiliare.it/annunci/" in lower
        )
        if has_listings:
            if "€" in html or 'class="in-price' in lower or "prezzo" in lower or "price_price" in lower:
                return False
        if "datadome" in lower or "captcha" in lower or "verifica umana" in lower:
            if has_listings:
                return False
            return True
        return super().detect_captcha(html)

    def get_total_count(self, html: str) -> int | None:
        """
        Extract Numero Annunci (total listings) from immobiliare.it HTML.

        Current site (2026-09) shows total as "1.061 risultati per: case in vendita Busto Arsizio"
        in ``div.ListingListHeader_title__mOXYa`` and also embeds it in ``__NEXT_DATA__`` JSON
        (dehydratedState.queries[0].state.data.{count,totalAds} and
        jotaiAtoms.searchInfo.resultsCount).  Legacy patterns like H1 "883 case in vendita"
        or seoData.description "1.061 annunci" are kept as fallbacks.  Handles Italian
        thousands dot (1.506 -> 1506).  Used to cap pagination: 40 total, 25 per page -> 2 pages.
        """
        try:
            import json
            import re

            from bs4 import BeautifulSoup

            soup = BeautifulSoup(html, "lxml")

            # 1) __NEXT_DATA__ JSON — most reliable (contains count, totalAds, resultsCount)
            next_data = soup.find("script", id="__NEXT_DATA__")
            if next_data and (next_data.string or next_data.get_text(strip=True)):
                try:
                    txt = next_data.string or next_data.get_text()
                    data = json.loads(txt)
                    # dehydratedState path
                    try:
                        qdata = data["props"]["pageProps"]["dehydratedState"]["queries"][0]["state"]["data"]
                        for key in ("count", "totalAds"):
                            val = qdata.get(key)
                            if isinstance(val, int) and val > 0:
                                return val
                    except Exception:
                        pass
                    # jotaiAtoms path
                    try:
                        val = data["props"]["pageProps"]["jotaiAtoms"]["searchInfo"]["resultsCount"]
                        if isinstance(val, int) and val > 0:
                            return val
                    except Exception:
                        pass
                    # generic fallback: search json text for count
                    # e.g. seoData still present
                except Exception:
                    pass

            # 2) ListingListHeader — "1.061 risultati per: ..."
            header = soup.select_one(".ListingListHeader_title__mOXYa, [data-cy='search-results-header']")
            if header:
                txt = header.get_text(separator=" ", strip=True)
                m = re.search(r"(\d{1,3}(?:\.\d{3})*|\d+)\s+risultati", txt, re.IGNORECASE)
                if m:
                    return int(m.group(1).replace(".", "").replace(",", ""))
                # also try generic number in header
                m = re.search(r"(\d{1,3}(?:\.\d{3})*|\d+)", txt)
                if m:
                    # ensure not false like "1 / 30" -> header only has total so safe
                    val = int(m.group(1).replace(".", "").replace(",", ""))
                    if val > 0 and val < 100000:
                        # Avoid picking pagination fragment if header contains "1 / 30"
                        # but header text is exactly "1.061 risultati per: ..." so val is total
                        if "risultati" in txt.lower():
                            return val

            # 3) Full-page scan for "X risultati" (new pattern) — before legacy "annunci"
            m = re.search(r"(\d{1,3}(?:\.\d{3})*)\s+risultati", html, re.IGNORECASE)
            if m:
                return int(m.group(1).replace(".", "").replace(",", ""))

            # 4) Try h1 or h2 containing "X case in vendita" (legacy)
            for tag in ("h1", "h2"):
                t = soup.find(tag)
                if t:
                    txt = t.get_text(separator=" ", strip=True)
                    m = re.search(r"(\d{1,3}(?:\.\d{3})*|\d+)\s+case", txt, re.IGNORECASE)
                    if m:
                        return int(m.group(1).replace(".", "").replace(",", ""))
            # Fallback: full page scan for "case in vendita" with number
            m = re.search(r"(\d{1,3}(?:\.\d{3})*)\s+case\s+in\s+vendita", html, re.IGNORECASE)
            if m:
                return int(m.group(1).replace(".", "").replace(",", ""))
            # Other pattern: "883 annunci" / seoData description "1.061 annunci di case..."
            m = re.search(r"(\d{1,3}(?:\.\d{3})*)\s+annunci", html, re.IGNORECASE)
            if m:
                return int(m.group(1).replace(".", "").replace(",", ""))
        except Exception:
            pass
        return None

    # -------------------------------------------------------------------
    # HTML parsing
    # -------------------------------------------------------------------
    def parse_html(self, html: str, base_url: str | None = None) -> List[Listing]:
        """
        Parse immobiliare.it search results page.

        Handles multiple possible card layouts for resilience against site updates.

        Args:
            html: Raw page HTML.
            base_url: Base URL for resolving relative links.

        Returns:
            List of Listing objects.
        """
        base = base_url or self.base_url
        soup = BeautifulSoup(html, "lxml")
        listings: List[Listing] = []

        # 2026-09: Current immobiliare.it layout uses <li class="ListItem_item__card__8WHcE" id="123...">
        # containing <div class="nd-mediaObject ..."> with <a class="Title_title__kPgMu" href="/annunci/123">
        # and <div class="Price_price__kHY5L"> + <div class="FeatureList_item__D3KYH" aria-label="60 m²">
        # Legacy selectors (in-search-result, nd-mediaObject) are kept for backwards compat.
        # We prefer li[id] to avoid agencies strip (no numeric id) and duplicate inner divs.
        cards = soup.select("li.ListItem_item__card__8WHcE, li.nd-list__item[id], div.nd-mediaObject")
        # Fallback for very old layouts or data-testid variants
        if not cards:
            cards = soup.select(
                "div.in-search-result, li.in-searchResult, article.in-card, "
                "[data-testid='listing-card'], .listing-card, .annuncio"
            )

        seen_urls: set[str] = set()
        for card in cards:
            try:
                # ----- URL -----
                # Current: a.Title_title__kPgMu href="/annunci/..." ; also generic /annunci/ anchor
                link_el = card.select_one(
                    "a[href*='/annunci/'], a.Title_title__kPgMu, a[class*='Title_title'], a.in-card__title, a.nd-mediaObject__title"
                )
                if not link_el:
                    # card may be the inner div.nd-mediaObject — parent li already has the link,
                    # but secondary check inside whole li
                    link_el = card.select_one("a[href]")
                href = link_el.get("href") if link_el else None  # type: ignore
                # Filter out non-listing links
                if href and "/annunci/" not in href:
                    # Try to find correct annunci link inside card
                    alt = card.select_one("a[href*='/annunci/']")
                    if alt:
                        href = alt.get("href")  # type: ignore
                    elif "immobiliare.it" not in href:
                        # Might be navigation; skip if href doesn't look like listing
                        href = None
                        alt2 = card.select_one("a")
                        if alt2:
                            href = alt2.get("href")  # type: ignore
                url = self._abs_url(href, base)  # type: ignore
                if not url or url == base or url == base + "/":
                    continue
                if "/annunci/" not in url:
                    continue
                if url in seen_urls:
                    continue
                seen_urls.add(url)

                # ----- Location -----
                # Current: title anchor text is the location, e.g. "Bilocale via Osoppo, San Michele, Busto Arsizio"
                # or "Appartamenti di nuova costruzione a Busto Arsizio" for projects.
                location = ""
                title_anchor = card.select_one("a[class*='Title_title'], a.Title_title__kPgMu")
                if title_anchor:
                    location = self._clean_text(title_anchor)
                    # Prefer title attribute if text is truncated
                    if not location:
                        location = (title_anchor.get("title") or "").strip()  # type: ignore
                if not location:
                    loc_el = card.select_one(
                        ".in-location, .nd-mediaObject__location, .annuncio__luogo, [data-testid='address']"
                    )
                    location = self._clean_text(loc_el) if loc_el else ""
                if not location:
                    title_el = card.select_one(".in-card__title, .annuncio__title")
                    location = self._clean_text(title_el) if title_el else ""
                if not location and link_el is not None:
                    # Use link text as last resort before generic fallback
                    location = self._clean_text(link_el)
                if not location:
                    # Skip listings without location (FR-DAT-01)
                    continue

                # ----- Price -----
                # Current: <div class="Price_price__kHY5L"><span>€ 199.000</span></div>
                price_el = card.select_one(
                    "[class*='Price_price'], .Price_price__kHY5L, .in-price, .nd-mediaObject__price, .annuncio__prezzo, [data-testid='price']"
                )
                price_text = self._clean_text(price_el) if price_el else ""
                # Also search within card text for € symbol (handles "da € 399.000" project ranges)
                if not price_text:
                    for el in card.select("*"):
                        t = self._clean_text(el)
                        if "€" in t and any(c.isdigit() for c in t):
                            # Prefer element with price class
                            cls = " ".join(el.get("class", [])) if el.get("class") else ""
                            if "price" in cls.lower() or "Price" in cls:
                                price_text = t
                                break
                    if not price_text:
                        for el in card.select("*"):
                            t = self._clean_text(el)
                            if "€" in t:
                                price_text = t
                                break
                price = self._extract_price(price_text) if price_text else None

                # ----- Surface -----
                # Current: <div class="FeatureList_item__D3KYH" aria-label="60 m²"> with aria-label containing surface
                # Note: debug_immobiliare.html stores "m²" as U+FFFD (replacement char) due to encoding
                # issue ("60 m�"), so we normalize it to "²" before extraction.  Also handle bare "184m".
                surface_text = ""
                # Try aria-label from FeatureList items first (most precise)
                feat_els = card.select("[class*='FeatureList_item'], .FeatureList_item__D3KYH, .in-features, .nd-mediaObject__features, .annuncio__features li, [data-testid='features']")
                for fe in feat_els:
                    aria = fe.get("aria-label", "")  # type: ignore
                    if aria:
                        surface_text += " " + aria
                    surface_text += " " + self._clean_text(fe)
                if not surface_text.strip():
                    surface_text = card.get_text(separator=" ", strip=True)
                else:
                    # Also append full card text as fallback for generic "m²" extraction
                    surface_text += " " + card.get_text(separator=" ", strip=True)
                # Normalize corrupted "m�" (FFFD) to "m²" and non-breaking spaces
                surface_text = surface_text.replace("\ufffd", "²").replace("\xa0", " ")
                surface = self._extract_surface(surface_text)
                # Fallback for bare "184m" / "184 m" without unit marker (description uses "184m al piano")
                if surface is None:
                    import re as _re

                    # Look for pattern like "184m" or "184 m" followed by word boundary, ignoring "metri" case already handled
                    m = _re.search(r"(\d+(?:[\.,]\d+)?)\s*m\b", surface_text, _re.IGNORECASE)
                    if m:
                        try:
                            val = float(m.group(1).replace(",", "."))
                            if 5 <= val <= 10000:
                                surface = val
                        except ValueError:
                            pass

                # ----- Energy class -----
                energy = self._extract_energy_class(card.get_text(separator=" ", strip=True))

                # ----- House type -----
                # Infer from title/location: "Bilocale", "Trilocale", "Quadrilocale", "Villa", etc.
                type_el = card.select_one(".in-type, .annuncio__tipologia, [data-testid='category']")
                type_text = self._clean_text(type_el) if type_el else ""
                if not type_text:
                    # Use title anchor text which contains typology
                    if title_anchor:
                        type_text = self._clean_text(title_anchor)
                    if not type_text:
                        type_text = card.get_text(separator=" ", strip=True)[:250]
                house_type = HouseType.from_raw(type_text)

                listing = Listing(
                    location=location,
                    source_site=self.source_name,
                    listing_url=url,
                    price_eur=price,
                    surface_sqm=surface,
                    energy_class=energy,
                    house_type=house_type,
                )
                listings.append(listing)

            except ValueError as exc:
                # FR-DAT-01: mandatory location missing -> skip
                logger.debug("Skipping card (validation): %s", exc)
                continue
            except Exception as exc:
                logger.debug("Error parsing card on %s: %s", self.source_name, exc)
                continue

        return listings
