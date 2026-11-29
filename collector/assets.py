"""Version static assets so a new page cannot reuse an older dashboard script."""
import hashlib
from pathlib import Path
import re


def version_assets(docs):
    page = docs / 'index.html'
    text = page.read_text(encoding='utf-8')
    for name in ('app.js', 'style.css'):
        version = hashlib.sha256((docs / name).read_bytes()).hexdigest()[:12]
        text = re.sub(r'((?:src|href)=["\'])' + re.escape(name) + r'(?:\?[^"\']*)?(["\'])',
                      lambda m: m[1] + name + '?v=' + version + m[2], text)
    page.write_text(text, encoding='utf-8')


if __name__ == '__main__':
    version_assets(Path(__file__).resolve().parents[1] / 'docs')
