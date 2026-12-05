"""
adapters/tempocasa.py — Adapter for tempocasa.it (stub, disabled)
Target: https://tempocasa.it/it/vendita/varese/busto-arsizio
"""

from __future__ import annotations

import logging
import re
from typing import List

from bs4 import BeautifulSoup

from housefinder.adapters.base import BaseAdapter
from housefinder.config import AppConfig
from housefinder.models import Listing

logger = logging.getLogger("housefinder.adapters.tempocasa")


class TempoCasaAdapter(BaseAdapter):
    source_name = "tempocasa.it"
    base_url = "https://tempocasa.it"
    max_pages = 5

    def build_search_url(self, config: AppConfig, page: int = 1) -> str:
        return f"{self.base_url}/it/vendita/varese/busto-arsizio"

    def detect_captcha(self, html: str) -> bool:
        # Tempocasa uses Cloudflare Turnstile / challenge-platform
        lower = html.lower()
        # If we see listings, never flag as captcha (similar to other adapters)
        has_listings = "immobile-card" in lower or "property-item" in lower or "prezzo" in lower
        if has_listings and "€" in html:
            # Check if challenge is present but listings are also present -> still not captcha
            # Only flag if no listings and challenge present
            if "casa in vendita" in lower and "busto arsizio" in lower:
                return False
        if "cloudflare" in lower or "challenge-platform" in lower or "cf-challenge" in lower or "turnstile" in lower:
            if has_listings:
                return False
            return True
        if "verifica" in lower and "umano" in lower:
            if has_listings:
                return False
            return True
        return super().detect_captcha(html)

    def get_total_count(self, html: str) -> int | None:
        try:
            from bs4 import BeautifulSoup
            import re
            soup = BeautifulSoup(html, "lxml")
            # Try pagination first (most reliable for this site)
            pag = soup.select_one("ul.pagination")
            if pag:
                max_page = 1
                for a in pag.find_all(["a", "button"]):
                    txt = a.get_text(strip=True)
                    if txt.isdigit():
                        try:
                            max_page = max(max_page, int(txt))
                        except:
                            pass
                # Each page has 12 listings (verified for Busto)
                per_page = len(soup.select("div.card.immobile-card"))
                if per_page == 0:
                    per_page = 12
                return max_page * per_page
            # Fallback: count articles
            arts = soup.select("div.card.immobile-card")
            if arts:
                # If pagination not found, return count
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

        # Tempocasa: listings are in <div class="card immobile-card"> but the details (h4, h5, meta) are in a sibling
        # Actually each listing is wrapped in <div class="property-item-wrapper"> or similar, containing <div class="card"> + details
        # The structure is: <div class="property-item-wrapper"> -> <div class="card immobile-card"> (image) + <div class="detail"> (h4, h5, p, property-meta)
        # But our earlier select found div.card with 12, but h4 was not inside div.card, it was outside
        # So we should look for the wrapper that contains both
        wrappers = soup.select("div.property-item-wrapper, article.property-item")
        if not wrappers:
            # Fallback to div.card
            wrappers = soup.select("div.card.immobile-card")
        
        # If still not found, try to find any div that contains both an image link to /it/vendita/ and a price
        if not wrappers:
            candidates = []
            for div in soup.find_all("div"):
                txt = div.get_text(separator=" ", strip=True)
                if "€" in txt and div.find("a", href=re.compile(r"/it/vendita/")) and len(txt) < 3000 and len(txt) > 100:
                    # Check if it looks like a card (has image and price)
                    if div.find("img") and div.find("h5", class_=re.compile(r"price")):
                        candidates.append(div)
            wrappers = candidates

        seen = set()
        for wrapper in wrappers:
            try:
                # Find the link: could be in h4 a or in foto-card-container a
                link_el = wrapper.find("a", href=re.compile(r"/it/vendita/"))
                if not link_el:
                    link_el = wrapper.find("a", href=True)
                href = link_el.get("href") if link_el else None
                if not href:
                    continue
                url = self._abs_url(href, base)
                if not url or url in seen:
                    continue
                # Only accept property pages
                if "/it/vendita/" not in url:
                    continue
                seen.add(url)

                # Location: from h4 or from property-label or from Via in description
                loc = ""
                h4 = wrapper.find("h4")
                if h4:
                    loc = self._clean_text(h4)
                    # h4 is like "BILOCALE AMIGO" not location, need city from label
                    label = wrapper.find("span", class_=re.compile(r"property-label"))
                    label_text = self._clean_text(label) if label else ""
                    if label_text:
                        loc = label_text
                    else:
                        # Try to find Via in description
                        desc = wrapper.find("p")
                        desc_text = self._clean_text(desc) if desc else ""
                        m_via = re.search(r"Via\s+[A-Za-z0-9\s\.,]+", desc_text)
                        if m_via:
                            loc = m_via.group(0)
                        else:
                            loc = label_text or h4.get_text(strip=True)[:60]
                if not loc or len(loc) < 3:
                    # Fallback to Via in card text
                    txt = wrapper.get_text(separator=" ", strip=True)
                    m_via = re.search(r"Via\s+[A-Za-z0-9\s\.,]+", txt)
                    if m_via:
                        loc = m_via.group(0)
                    else:
                        # Use city from label or title
                        loc = txt[:80]
                # Ensure location contains city: if loc is just "BILOCALE AMIGO", try to get city from label
                if loc and "BUSTO" not in loc.upper() and "VARESE" not in loc.upper():
                    # Try to find city in wrapper's text
                    txt2 = wrapper.get_text(separator=" ", strip=True)
                    m_city = re.search(r"BUSTO ARSIZIO|BORSANO|VARESE", txt2, re.I)
                    if m_city:
                        loc = m_city.group(0)

                # Price
                price_el = wrapper.find("h5", class_=re.compile(r"price"))
                price_text = self._clean_text(price_el) if price_el else ""
                if not price_text:
                    # Search for € in wrapper
                    for el in wrapper.find_all(string=re.compile(r"€")):
                        price_text = el.strip()
                        break
                    if not price_text:
                        price_text = wrapper.get_text(separator=" ", strip=True)
                price = self._extract_price(price_text) if price_text else None
                if price is None:
                    price = self._extract_price(wrapper.get_text(separator=" ", strip=True))

                # Surface from property-meta-size
                surface = None
                meta_size = wrapper.find("span", class_=re.compile(r"property-meta-size"))
                if meta_size:
                    # The size is like "67" with title Superficie, but the text is just number
                    surface_text = self._clean_text(meta_size)
                    try:
                        surface = float(surface_text.replace(",", "."))
                    except:
                        surface = self._extract_surface(surface_text)
                if surface is None:
                    surface = self._extract_surface(wrapper.get_text(separator=" ", strip=True))

                # Try alternative: look for meta with title Superficie
                if surface is None:
                    for span in wrapper.select("span[title]"):
                        title = span.get("title", "")
                        if "Superficie" in title:
                            txt = self._clean_text(span)
                            try:
                                surface = float(txt.replace(",", "."))
                                break
                            except:
                                pass

                house_type = HouseType.from_raw(self._clean_text(h4) if h4 else wrapper.get_text(separator=" ", strip=True)[:100])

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
                logger.debug(f"Parse error tempocasa: {exc}")
                continue

        return listings
