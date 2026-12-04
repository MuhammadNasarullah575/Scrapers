import re

files_to_patch = ['TECX_scraper.py', 'TDUP_scraper.py', 'TELA_scraper.py', 'TNGX_scraper.py', 'TCOM_scraper.py']

for fname in files_to_patch:
    with open(fname, 'r', encoding='utf-8') as f:
        code = f.read()

    # If TCOM, ensure the right URL is in urls list
    if fname == 'TCOM_scraper.py':
        code = code.replace(
            'self.urls = urls or [self.BASE_URL]',
            'self.urls = urls or ["https://investors.trip.com/news-events/news-releases", self.BASE_URL]'
        )

    # Enhance scrape_html to check container heading and slug
    old_block = '''                    raw_title = self.clean_text(a.get_text()) or a.get("title") or a.get("aria-label") or ""
                    if not raw_title or len(raw_title) < 15:
                        heading = a.find(["h1", "h2", "h3", "h4", "h5", "p"])
                        if heading:
                            raw_title = self.clean_text(heading.get_text())
                    if (not raw_title or len(raw_title) < 15) and a.parent:
                        raw_title = self.clean_text(a.parent.get_text())

                    if not self.is_valid_headline(raw_title, href):
                        continue'''

    new_block = '''                    raw_title = self.clean_text(a.get_text()) or a.get("title") or a.get("aria-label") or ""
                    if not self.is_valid_headline(raw_title, href):
                        art_parent = a.find_parent(["article", "tr", "li", "div"])
                        if art_parent:
                            h_el = art_parent.find(["h1", "h2", "h3", "h4", "h5"])
                            if h_el and self.is_valid_headline(h_el.get_text().strip(), href):
                                raw_title = self.clean_text(h_el.get_text())
                        if not self.is_valid_headline(raw_title, href) and any(kw in href.lower() for kw in ["news-release", "press-release", "/news/", "/article/"]):
                            slug_candidate = href.rstrip("/").split("/")[-1].replace("-", " ").title()
                            if len(slug_candidate) >= 15:
                                raw_title = slug_candidate

                    if not self.is_valid_headline(raw_title, href):
                        continue'''

    if old_block in code:
        code = code.replace(old_block, new_block)
        with open(fname, 'w', encoding='utf-8') as f:
            f.write(code)
        print(f"Successfully patched {fname}")
    else:
        print(f"Old block not matched in {fname}")
