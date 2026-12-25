from __future__ import annotations

import re
from email.message import EmailMessage

from .common import (
    detect_source_site,
    email_html_soups,
    email_to_text,
    extract_address,
    extract_price,
    extract_rooms,
    extract_surface,
    find_urls,
    parse_generic_listing,
    split_listing_blocks,
)
from .properstar import parse_email as parse_properstar_email


def _parse_html_listings(msg: EmailMessage) -> list[dict]:
    entries = []
    seen = set()
    hosts = ('immobilier.ch', 'brevo.immobilier.ch')

    for soup in email_html_soups(msg):
        card_tables = []
        for table in soup.find_all('table'):
            text = ' '.join(table.stripped_strings)
            if not all(token in text.lower() for token in ('chf', 'm²', 'pièce')):
                continue
            card_tables.append((table, text))

        for table, text in card_tables:
            if any(
                descendant in [candidate for candidate, _ in card_tables]
                for descendant in table.find_all('table')
            ):
                continue

            address = extract_address(text)
            if not address:
                location_match = re.search(
                    r'pi[eè]ces?\s+(.+?)\s+\d+(?:[.,]\d+)?\s*m²',
                    text,
                    re.I,
                )
                if location_match:
                    address = extract_address(location_match.group(1).strip())
                    if not address:
                        address = location_match.group(1).strip()
            price = extract_price(text)
            rooms = extract_rooms(text)
            surface = extract_surface(text)
            if not address or price is None:
                continue

            normalized = ' '.join(text.lower().split())
            if normalized in seen:
                continue
            seen.add(normalized)
            urls = [
                anchor.get('href', '')
                for anchor in table.find_all('a', href=True)
                if any(host in anchor['href'].lower() for host in hosts)
            ]
            location = address.split(',', 1)[0].strip()
            title = f"Appartement {rooms:g} pièces - {location}" if rooms is not None else location
            entries.append({
                'price': price,
                'rooms': rooms,
                'surface_m2': surface,
                'address': address,
                'url': urls[0] if urls else 'https://www.immobilier.ch',
                'source_site': 'immobilier',
                'source': 'email_alert',
                'title': title,
            })

    return entries


def parse_email(msg: EmailMessage) -> list[dict]:
    """Immobilier.ch alerts are parsed as a dedicated source, not as Properstar."""
    source = detect_source_site(msg)
    if source != 'immobilier':
        return parse_properstar_email(msg)

    html_entries = _parse_html_listings(msg)
    if html_entries:
        return html_entries

    text = email_to_text(msg)
    if not text:
        return []
    hosts = ('immobilier.ch', 'brevo.immobilier.ch')
    urls = find_urls(text, hosts)
    default_url = urls[0] if urls else 'https://www.immobilier.ch'
    blocks = split_listing_blocks(text, hosts)
    entries = []
    for block in blocks:
        lower = block.lower()
        if 'body{' in lower or 'html' in lower or 'nouvelles images' in lower:
            continue
        if any(token in lower for token in ['new listings', 'new properties', 'property suggestions', 'manage notifications', 'see more']):
            if not any(token in lower for token in ['chf', 'rooms', 'pièces', 'zimmer', 'm²', 'm2', 'surface', 'appartement', 'maison', 'villa', 'terrain', 'nouveau quartier', 'route du lac', 'avenue', 'lausanne', 'prilly', 'denges']):
                continue
        if not any(token in lower for token in ['chf', 'rooms', 'pièces', 'zimmer', 'm²', 'm2', 'surface', 'appartement', 'maison', 'villa', 'terrain', 'lausanne', 'prilly', 'denges']):
            continue
        address = extract_address(block)
        if not address:
            continue
        parsed = parse_generic_listing(block, (find_urls(block, hosts) or [default_url])[0], 'immobilier', hosts)
        for entry in parsed:
            entry['source_site'] = 'immobilier'
            entry['title'] = entry.get('address') or 'immobilier.ch listing'
            entries.append(entry)
    if not entries:
        lowered = text.lower()
        if any(token in lowered for token in ['new listings', 'new properties', 'property suggestions', 'manage notifications', 'see more']):
            return []
        fallback = parse_generic_listing(text, default_url, 'immobilier', hosts)
        for entry in fallback:
            entry['source_site'] = 'immobilier'
            entry['title'] = entry.get('address') or 'immobilier.ch listing'
        return fallback
    # Ignore generic summary addresses that look like outbound contact info instead of a property.
    entries = [entry for entry in entries if entry.get('address') and not any(token in (entry.get('address') or '').lower() for token in ['se désinscrire', 'contactez l\'agence', 'properstar.com', 'contact', 'unsubscribe'])]
    return entries


__all__ = ['parse_email']
