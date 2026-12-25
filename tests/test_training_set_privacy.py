"""The sample emails are committed, so they must not identify whoever received them."""
import base64
import re
import zlib
from email import policy
from email.parser import BytesParser
from pathlib import Path
from urllib.parse import unquote

import pytest

TRAINING_SET = Path(__file__).parents[1] / 'data' / 'email_training_set'
SAMPLES = sorted(TRAINING_SET.glob('*/*.eml')) + sorted(TRAINING_SET.glob('*/*.json'))
EMAIL_RE = re.compile(r'[\w.+-]+@[\w-]+(?:\.[\w-]+)+')
PUBLIC_SENDERS = {
    'service@info.comparis.ch', 'info@comparis.ch', 'mail@immobilier.ch',
    'noreply@notification.immoscout24.ch', 'no-reply@support.lookmove.ch',
    'info@lookmove.ch', 'no-reply@newhome.ch', 'noreply@properstar.com',
}


def _decoded_tokens(text):
    """Tracking links often hide the recipient in base64, sometimes compressed."""
    for token in set(re.findall(r'[A-Za-z0-9_+-]{16,}', text)):
        for start in range(4):
            chunk = token[start:]
            chunk = chunk[:len(chunk) - len(chunk) % 4] if len(chunk) % 4 == 1 else chunk + '=' * (-len(chunk) % 4)
            try:
                raw = base64.b64decode(chunk, altchars=b'-_')
            except ValueError:
                continue
            yield raw.decode('latin-1')
            if start == 0:
                try:
                    yield zlib.decompressobj().decompress(raw).decode('latin-1')
                except zlib.error:
                    pass


def find_personal_addresses(path):
    data = path.read_bytes()
    if path.suffix == '.eml':
        message = BytesParser(policy=policy.default).parsebytes(data)
        texts = [f'{value}' for name, value in message.items() if name != 'Message-ID']
        texts += [part.get_content() for part in message.walk() if not part.is_multipart()]
    else:
        texts = [data.decode('utf-8')]
    found = set()
    for text in texts:
        for candidate in (text, unquote(text), *map(unquote, _decoded_tokens(text))):
            # Random bytes can look like an address, so require a plausible domain.
            found |= {
                address.lower() for address in EMAIL_RE.findall(candidate)
                if re.search(r'\.(?:ch|com|net|org|ai|fr|de)$', address.lower())
            }
    return found - PUBLIC_SENDERS - {'subscriber@example.com'}


@pytest.mark.parametrize('path', SAMPLES, ids=lambda path: path.name)
def test_sample_contains_no_personal_address(path):
    assert find_personal_addresses(path) == set()
