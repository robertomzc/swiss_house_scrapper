"""Parsers for inbound listing email alerts."""

from collections import Counter

from .common import detect_source_site
from .comparis import parse_email as parse_comparis_email
from .immobilier import parse_email as parse_immobilier_email
from .immoscout24 import parse_email as parse_immoscout_email
from .lookmove import parse_email as parse_lookmove_email
from .newhome import parse_email as parse_newhome_email
from .properstar import parse_email as parse_properstar_email
from ..model import extract_npa


PARSER_MAP = {
    'immoscout24': parse_immoscout_email,
    'immobilier': parse_immobilier_email,
    'lookmove': parse_lookmove_email,
    'comparis': parse_comparis_email,
    'newhome': parse_newhome_email,
    'properstar': parse_properstar_email,
}


def parse_email(msg):
    """Parse a message using the site-specific parser corresponding to the sender/domain."""
    source = detect_source_site(msg)
    parser = PARSER_MAP.get(source, parse_immoscout_email)
    entries = parser(msg)
    url_counts = Counter(entry.get('url') for entry in entries)
    for entry in entries:
        if url_counts[entry.get('url')] > 1:
            # A text fallback gave several listings the same link: no link beats a wrong one.
            entry['url'] = None
        if entry.get('npa') is None:
            entry['npa'] = extract_npa(entry.get('address'))
    return entries


__all__ = [
    'parse_email',
    'PARSER_MAP',
    'parse_immoscout_email',
    'parse_immobilier_email',
    'parse_lookmove_email',
    'parse_comparis_email',
    'parse_newhome_email',
    'parse_properstar_email',
]
