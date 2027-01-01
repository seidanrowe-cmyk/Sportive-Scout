"""Saves the front page as a plain website in docs/, for GitHub Pages.

    python -m src.web.export

The page is the app's own, so the two never drift apart. Links into the app go to
the project on GitHub instead, because docs/ has no app behind it.
"""
import re
import shutil

from src import config
from src.web import create_app, server

DOCS = config.ROOT / "docs"
REPO = "https://github.com/seidanrowe-cmyk/Sportive-Scout"
FILES = ["site.css", "home.css", "home.js", "site.js", "scrollcraft.js", "scrollcraft-LICENSE.txt",
         "mark.svg", "fonts"]


def page():
    html = create_app().test_client().get("/about", base_url="http://localhost").text
    html = re.sub(r'(href|src)="/static/([^"?]+)(\?[^"]*)?"', r'\1="assets/\2"', html)
    html = re.sub(r'<nav aria-label="Main">.*?</nav>',
                  f'<nav aria-label="Main"><a href="{REPO}">Get it on GitHub</a></nav>', html, flags=re.S)
    html = re.sub(r'<a class="see".*?</a>',
                  '<a class="see" href="sample-packet.pdf">See a sample report (PDF)</a>', html)
    html = re.sub(r'<a class="btn big" href="[^"]*">.*?</a>',
                  f'<a class="btn big" href="{REPO}#start-it">Get Sportive Scout</a>', html)
    html = re.sub(r'<p><a href="[^"]*">About Sportive Scout</a></p>\s*', "", html)
    return html.replace('class="brand" href="/"', 'class="brand" href="./"')


def main():
    from src import coach_pdf
    assets = DOCS / "assets"
    shutil.rmtree(assets, ignore_errors=True)
    assets.mkdir(parents=True)
    for name in FILES:
        source = server.STATIC / name
        (shutil.copytree if source.is_dir() else shutil.copy)(source, assets / name)
    (DOCS / "index.html").write_text(page(), encoding="utf-8")
    (DOCS / "sample-packet.pdf").write_bytes(coach_pdf.build_pdf(*server.profiles("sample")))
    print(f"Saved {DOCS / 'index.html'}")


if __name__ == "__main__":
    main()
