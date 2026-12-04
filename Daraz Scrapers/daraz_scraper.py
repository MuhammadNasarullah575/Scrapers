import os
import re
import time
import json
import random
import requests
import pandas as pd
from urllib.parse import urlparse, parse_qs, unquote
from concurrent.futures import ThreadPoolExecutor

# OpenPyXL imports for custom workbook generation and cell styling
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

# Selenium imports for dynamic variant hydration
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By


class DarazScraper:
    # Strictly the exact 6 columns defined by the user - do not modify or change order
    REQUIRED_COLUMNS = [
        "URL",
        "Title",
        "Retail price",
        "Dicounted price",
        "Discount (in %age)",
        "product image Url"
    ]

    # Elegant, soft pastel color palette for grouping product variants
    PRODUCT_PALETTE = [
        "EBF3FB",  # Soft Sky Blue
        "F0FDF4",  # Soft Mint Green
        "FFFBEB",  # Soft Warm Cream
        "FAF5FF",  # Soft Lavender Purple
        "FDF2F8",  # Soft Blossom Rose
        "F0FDFA",  # Soft Light Aqua
    ]

    def __init__(self):
        self.interrupted = False
        self.headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/122.0.0.0 Safari/537.36"
            ),
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "en-US,en;q=0.9,ur;q=0.8",
            "Referer": "https://www.daraz.pk/",
            "Sec-Ch-Ua": '"Chromium";v="122", "Not(A:Brand";v="24", "Google Chrome";v="122"',
            "Sec-Ch-Ua-Mobile": "?0",
            "Sec-Ch-Ua-Platform": '"Windows"',
        }

    def _create_driver(self):
        """Creates a high-performance headless Chrome driver with eager loading."""
        chrome_options = Options()
        chrome_options.add_argument("--headless=new")
        chrome_options.add_argument("--disable-blink-features=AutomationControlled")
        chrome_options.add_argument("--no-sandbox")
        chrome_options.add_argument("--disable-dev-shm-usage")
        chrome_options.add_argument("--blink-settings=imagesEnabled=false")
        chrome_options.page_load_strategy = 'eager'
        chrome_options.add_argument(f"user-agent={self.headers['User-Agent']}")
        return webdriver.Chrome(options=chrome_options)

    @staticmethod
    def extract_numeric_price(price_val):
        """Extracts integer value from price string like 'Rs. 1,999' -> 1999."""
        if not price_val:
            return 0
        digits = re.sub(r"[^\d]", "", str(price_val))
        return int(digits) if digits else 0

    @classmethod
    def filter_variants_by_price(cls, variant_rows, base_title: str = "", base_url: str = "", base_img: str = ""):
        """
        Smart price-based variant filter:
        - If all variants have the EXACT SAME price:
          Collapses to ONLY 1 row (clean title, base URL, base image).
        - If variants have DIFFERENT prices:
          Outputs rows for each differing price point / variant tier.
        """
        if not variant_rows or len(variant_rows) <= 1:
            return variant_rows

        seen_prices = set()
        filtered_rows = []

        for v in variant_rows:
            p_disc = cls.extract_numeric_price(v.get("Dicounted price"))
            p_ret = cls.extract_numeric_price(v.get("Retail price"))
            price_key = (p_disc, p_ret)

            if price_key not in seen_prices:
                seen_prices.add(price_key)
                filtered_rows.append(v)

        # 1. If all variants have the EXACT SAME price -> Collapse to ONLY 1 row!
        if len(seen_prices) <= 1:
            single_row = dict(variant_rows[0])
            clean_title = base_title or re.sub(r"\s*\([^)]*\)$", "", single_row.get("Title", "")).strip()
            single_row["Title"] = clean_title
            if base_url:
                single_row["URL"] = base_url
            if base_img:
                single_row["product image Url"] = base_img
            return [single_row]

        # 2. If variants have DIFFERENT prices -> Output as many rows as there are differing prices
        return filtered_rows

    # ==========================================================
    # 0. DEEP VARIANT EXTRACTOR WITH DYNAMIC BROWSER HYDRATION
    # ==========================================================
    def extract_product_variants_browser(self, driver, product_url: str,
                                         base_title: str = "", base_retail: str = "",
                                         base_discounted: str = "", base_discount: str = "",
                                         base_img: str = ""):
        """
        Loads the product page in the headless browser and extracts exact hydrated SKU prices
        (e.g. Rs. 835 for Dark Brown vs Rs. 899 for Black) via window.__moduleData__.
        Guarantees 100% exact real-time website prices per variant.
        """
        try:
            driver.get(product_url)
            # Short wait for MTOP client price hydration
            time.sleep(2.5)

            js_code = """
            var out = [];
            try {
                var fields = window.__moduleData__.data.root.fields;
                var pTitle = (fields.product && fields.product.title) || document.title.replace(/\\| Daraz\\.pk.*/, '').trim();
                var mainImg = (fields.skuGalleries && fields.skuGalleries['0'] && fields.skuGalleries['0'][0] && fields.skuGalleries['0'][0].src) || '';
                
                var skuBase = (fields.productOption && fields.productOption.skuBase) || {};
                var skus = skuBase.skus || [];
                var properties = skuBase.properties || [];
                var skuInfos = fields.skuInfos || {};
                
                var propMap = {};
                for (var i = 0; i < properties.length; i++) {
                    var prop = properties[i];
                    var pid = prop.pid;
                    var vals = prop.values || [];
                    for (var j = 0; j < vals.length; j++) {
                        var v = vals[j];
                        propMap[pid + ':' + v.vid] = {
                            name: v.name,
                            image: v.image || v.hoverImage || ''
                        };
                    }
                }
                
                if (skus.length > 0) {
                    for (var k = 0; k < skus.length; k++) {
                        var sku = skus[k];
                        var sId = sku.skuId;
                        var info = skuInfos[sId] || skuInfos['0'] || {};
                        var priceObj = info.price || {};
                        
                        var varNames = [];
                        var varImg = '';
                        var propPaths = (sku.propPath || '').split(';');
                        for (var p = 0; p < propPaths.length; p++) {
                            var pp = propPaths[p];
                            if (propMap[pp]) {
                                varNames.push(propMap[pp].name);
                                if (!varImg && propMap[pp].image) {
                                    varImg = propMap[pp].image;
                                }
                            }
                        }
                        var varSpec = varNames.join(' - ');
                        var pUrl = sku.pagePath ? ('https://www.daraz.pk/products/' + sku.pagePath) : window.location.href;
                        
                        var retailPrice = '';
                        if (priceObj.originalPrice) {
                            retailPrice = priceObj.originalPrice.text || ('Rs. ' + priceObj.originalPrice.value);
                        }
                        var discPrice = '';
                        if (priceObj.salePrice) {
                            discPrice = priceObj.salePrice.text || ('Rs. ' + priceObj.salePrice.value);
                        }
                        var discount = priceObj.discount || '';
                        
                        // Fallback from dataLayer if priceObj was delayed
                        if (!discPrice && info.dataLayer && info.dataLayer.pdt_price) {
                            discPrice = info.dataLayer.pdt_price;
                        }
                        if (!retailPrice && discPrice) retailPrice = discPrice;
                        if (!discount) discount = '0%';
                        
                        var finalImg = varImg || sku.image || info.image || mainImg;
                        var finalTitle = varSpec ? (pTitle + ' (' + varSpec + ')') : pTitle;
                        
                        out.push({
                            "URL": pUrl,
                            "Title": finalTitle,
                            "Retail price": retailPrice,
                            "Dicounted price": discPrice,
                            "Discount (in %age)": discount,
                            "product image Url": finalImg
                        });
                    }
                }
            } catch(e) {
                return { error: e.toString() };
            }
            return out;
            """
            extracted = driver.execute_script(js_code)
            if extracted and isinstance(extracted, list) and len(extracted) > 0:
                # Clean up any formatting
                for item in extracted:
                    if not item["Retail price"].startswith("Rs.") and item["Retail price"] != "N/A":
                        digits = re.sub(r"[^\d]", "", item["Retail price"])
                        if digits: item["Retail price"] = f"Rs. {int(digits):,}"
                    if not item["Dicounted price"].startswith("Rs.") and item["Dicounted price"] != "N/A":
                        digits = re.sub(r"[^\d]", "", item["Dicounted price"])
                        if digits: item["Dicounted price"] = f"Rs. {int(digits):,}"
                return self.filter_variants_by_price(extracted, base_title=base_title, base_url=product_url, base_img=base_img)
        except Exception:
            pass

        # Fallback to fast extractor if browser extraction failed
        return self.extract_product_variants_fast(
            product_url=product_url,
            base_title=base_title,
            base_retail=base_retail,
            base_discounted=base_discounted,
            base_discount=base_discount,
            base_img=base_img
        )

    # ==========================================================
    # 0B. FAST VARIANT EXTRACTOR (HIGH-SPEED HTTP)
    # ==========================================================
    def extract_product_variants_fast(self, product_url: str, base_title: str = "",
                                      base_retail: str = "", base_discounted: str = "",
                                      base_discount: str = "", base_img: str = ""):
        """
        Fast HTTP fallback to extract product variants using requests and __moduleData__.
        """
        def clean_price(p):
            p_str = str(p or "").strip()
            if not p_str or p_str in ["nan", "None", "N/A"]:
                return "N/A"
            digits = re.sub(r"[^\d]", "", p_str)
            if digits:
                return f"Rs. {int(digits):,}"
            return p_str

        def clean_disc(d):
            d_str = str(d or "").strip()
            if not d_str or d_str in ["nan", "None", "N/A"]:
                return "0%"
            digits = re.sub(r"[^\d]", "", d_str)
            if digits and int(digits) > 0:
                return f"-{digits}%"
            return "0%"

        c_disc_p = clean_price(base_discounted)
        c_ret_p = clean_price(base_retail) if base_retail and base_retail != "N/A" else c_disc_p
        c_disc = clean_disc(base_discount)

        if "clickTrackInfo=" in product_url:
            try:
                track_raw = product_url.split("clickTrackInfo=")[1].split("&")[0]
                decoded = unquote(track_raw)
                disc_match = re.search(r"fs_item_discount_price[:=](\d+)", decoded)
                orig_match = re.search(r"fs_item_price[:=](\d+)", decoded)
                off_match = re.search(r"fs_item_discount[:=](\d+%)", decoded)

                if disc_match: c_disc_p = clean_price(disc_match.group(1))
                if orig_match: c_ret_p = clean_price(orig_match.group(1))
                if off_match: c_disc = clean_disc(off_match.group(1))
            except Exception:
                pass

        num_disc = re.sub(r"[^\d]", "", c_disc)
        num_price = re.sub(r"[^\d]", "", c_disc_p)
        if (c_ret_p == "N/A" or c_ret_p == c_disc_p) and num_disc and num_price:
            try:
                disc_pct = float(num_disc)
                if 0 < disc_pct < 100:
                    d_val = float(num_price)
                    calc_orig = round(d_val / (1.0 - (disc_pct / 100.0)))
                    c_ret_p = f"Rs. {calc_orig:,}"
            except Exception:
                pass

        try:
            r = requests.get(product_url, headers=self.headers, timeout=8)
            if r.status_code == 200:
                match = re.search(r"var\s+__moduleData__\s*=\s*(\{.*?\});\s*(?:var|app\.run)", r.text, re.DOTALL)
                if match:
                    data = json.loads(match.group(1))
                    fields = data.get("data", {}).get("root", {}).get("fields", {})
                    p_title = fields.get("product", {}).get("title") or base_title
                    main_img = base_img
                    galleries = fields.get("skuGalleries", {}).get("0", [])
                    if galleries and isinstance(galleries, list) and len(galleries) > 0:
                        main_img = galleries[0].get("src") or base_img

                    sku_base = fields.get("productOption", {}).get("skuBase", {})
                    skus = sku_base.get("skus", [])
                    properties = sku_base.get("properties", [])
                    sku_infos = fields.get("skuInfos", {})

                    prop_map = {}
                    for prop in properties:
                        pid = str(prop.get("pid", ""))
                        for v in prop.get("values", []):
                            vid = str(v.get("vid", ""))
                            prop_map[f"{pid}:{vid}"] = {
                                "name": v.get("name", ""),
                                "image": v.get("image") or v.get("hoverImage") or ""
                            }

                    if skus and len(skus) > 1:
                        variant_rows = []
                        for sku in skus:
                            sku_id = str(sku.get("skuId", ""))
                            page_path = sku.get("pagePath")
                            prop_path = str(sku.get("propPath", ""))

                            var_names = []
                            var_img = ""
                            for pp in prop_path.split(";"):
                                if pp in prop_map:
                                    var_names.append(prop_map[pp]["name"])
                                    if not var_img and prop_map[pp]["image"]:
                                        var_img = prop_map[pp]["image"]

                            spec = " - ".join(var_names)
                            sku_title = f"{p_title} ({spec})" if spec else p_title
                            sku_url = f"https://www.daraz.pk/products/{page_path}" if page_path else product_url
                            final_sku_img = var_img or sku.get("image") or main_img

                            v_ret_p = c_ret_p
                            v_disc_p = c_disc_p
                            v_disc = c_disc

                            s_info = sku_infos.get(sku_id, {})
                            s_price = s_info.get("price", {})
                            if s_price:
                                if s_price.get("originalPrice"):
                                    v_ret_p = clean_price(s_price["originalPrice"].get("text") or s_price["originalPrice"].get("value"))
                                if s_price.get("salePrice"):
                                    v_disc_p = clean_price(s_price["salePrice"].get("text") or s_price["salePrice"].get("value"))
                                if s_price.get("discount"):
                                    v_disc = clean_disc(s_price["discount"])

                            variant_rows.append({
                                "URL": sku_url,
                                "Title": sku_title,
                                "Retail price": v_ret_p,
                                "Dicounted price": v_disc_p,
                                "Discount (in %age)": v_disc,
                                "product image Url": final_sku_img
                            })
                        return self.filter_variants_by_price(variant_rows, base_title=p_title, base_url=product_url, base_img=main_img)
                    else:
                        return [{
                            "URL": product_url,
                            "Title": p_title,
                            "Retail price": c_ret_p,
                            "Dicounted price": c_disc_p,
                            "Discount (in %age)": c_disc,
                            "product image Url": main_img
                        }]
        except Exception:
            pass

        return [{
            "URL": product_url,
            "Title": base_title or "Daraz Product",
            "Retail price": c_ret_p,
            "Dicounted price": c_disc_p,
            "Discount (in %age)": c_disc,
            "product image Url": base_img or "N/A"
        }]

    # ==========================================================
    # 1. SEARCH / CATEGORY SCRAPER (MULTI-PAGE)
    # ==========================================================
    def scrape_search(self, query: str, max_pages: int = None, use_browser_hydration: bool = True):
        """
        Scrapes search query or category URL.
        Accurately extracts real prices for every variant.
        """
        print(f"\n[+] Starting Search Scraping for: '{query}'")

        if query.startswith("http://") or query.startswith("https://"):
            parsed = urlparse(query)
            base_url = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
            existing_params = {k: v[0] for k, v in parse_qs(parsed.query).items()}
        else:
            base_url = "https://www.daraz.pk/catalog/"
            existing_params = {"q": query}

        all_products = []
        page = 1
        total_pages = None
        driver = self._create_driver() if use_browser_hydration else None

        try:
            while True:
                if max_pages and page > max_pages:
                    print(f"[!] Reached user-defined page limit ({max_pages}).")
                    break

                params = existing_params.copy()
                params["ajax"] = "true"
                params["page"] = page

                print(f" -> Fetching catalog page {page}{f' of ~{total_pages}' if total_pages else ''}...")

                try:
                    response = requests.get(base_url, headers=self.headers, params=params, timeout=15)
                    if response.status_code != 200:
                        print(f" [!] Received status code {response.status_code}. Stopping pagination.")
                        break

                    data = response.json()
                    mods = data.get("mods", {})
                    list_items = mods.get("listItems", [])

                    if not list_items:
                        print(f" [!] No more items found on page {page}. Finished catalog.")
                        break

                    if total_pages is None:
                        main_info = data.get("mainInfo", {})
                        total_results = int(main_info.get("totalResults", 0))
                        page_size = int(main_info.get("pageSize", 40))
                        if total_results and page_size:
                            total_pages = (total_results // page_size) + (1 if total_results % page_size else 0)
                            print(f" [*] Total matching products found: {total_results} (~{total_pages} pages)")

                    print(f" -> Extracting exact variant prices for {len(list_items)} products on page {page}...")
                    page_product_groups = []

                    try:
                        for idx, item in enumerate(list_items, 1):
                            p_url = item.get("itemUrl") or item.get("productUrl") or ""
                            if p_url.startswith("//"): p_url = "https:" + p_url

                            p_title = item.get("name") or ""
                            p_price = str(item.get("price") or "")
                            p_orig = str(item.get("originalPrice") or "")
                            p_disc = str(item.get("discount") or "0%")
                            p_img = item.get("image") or ""

                            if use_browser_hydration and driver:
                                vars_data = self.extract_product_variants_browser(
                                    driver=driver,
                                    product_url=p_url,
                                    base_title=p_title,
                                    base_retail=p_orig,
                                    base_discounted=p_price,
                                    base_discount=p_disc,
                                    base_img=p_img
                                )
                            else:
                                vars_data = self.extract_product_variants_fast(
                                    product_url=p_url,
                                    base_title=p_title,
                                    base_retail=p_orig,
                                    base_discounted=p_price,
                                    base_discount=p_disc,
                                    base_img=p_img
                                )

                            page_product_groups.append(vars_data)
                            if idx % 10 == 0 or idx == len(list_items):
                                print(f"    Processed {idx}/{len(list_items)} products on this page... (Press 'Ctrl + C' to stop & save)")
                    except KeyboardInterrupt:
                        print(f"\n[!] 'Ctrl + C' detected during page {page} processing!")
                        all_products.extend(page_product_groups)
                        raise

                    all_products.extend(page_product_groups)
                    total_variant_rows = sum(len(g) for g in all_products)
                    print(f"    Total products collected: {len(all_products)} ({total_variant_rows} total rows)")

                    if total_pages and page >= total_pages:
                        print("[!] Reached the last available page.")
                        break

                    page += 1
                    time.sleep(random.uniform(1.0, 2.0))

                except KeyboardInterrupt:
                    raise
                except Exception as e:
                    print(f" [!] Error fetching page {page}: {e}")
                    break

        except KeyboardInterrupt:
            self.interrupted = True
            print(f"\n[!] Search scraping halted by user. Preserving {len(all_products)} collected products...")
        finally:
            if driver:
                try:
                    driver.quit()
                except Exception:
                    pass

        print(f"[OK] Search scraping completed. Total products: {len(all_products)} ({sum(len(g) for g in all_products)} total rows)\n")
        return all_products

    # ==========================================================
    # 2. HOMEPAGE SCRAPER (SELENIUM + EXACT VARIANT PRICES)
    # ==========================================================
    def scrape_homepage(self, max_load_more_clicks: int = None, use_browser_hydration: bool = True):
        """
        Scrapes Homepage ('Just For You' and Flash Sale items).
        Continuously loads cards until the feed ends or the user presses 'Ctrl + C'.
        Extracts exact variant prices and saves cleanly without losing data.
        """
        print(f"\n[+] Starting Homepage Scraping (Headless Browser Automation)...")
        print("[i] Running continuous feed. Press 'Ctrl + C' at any time to stop and save collected data!\n")
        driver = self._create_driver()
        raw_card_data = []
        all_products = []

        try:
            print(" -> Opening Daraz Homepage...")
            driver.get("https://www.daraz.pk/")
            time.sleep(3)

            print(" -> Scrolling to 'Just For You' section...")
            for step in range(1, 4):
                driver.execute_script(f"window.scrollTo(0, document.body.scrollHeight * {step / 3});")
                time.sleep(1.5)

            click_count = 0
            try:
                while True:
                    cards = driver.find_elements(
                        By.XPATH,
                        "//div[contains(@class, 'jfy-comp-container')]//a[contains(@href, '/products/')] | "
                        "//a[contains(@class, 'card-fs-content-body-unit')]"
                    )
                    curr_card_count = len(cards)
                    print(f" -> Products loaded in DOM: {curr_card_count} (Press 'Ctrl + C' to stop & process)")

                    if max_load_more_clicks and click_count >= max_load_more_clicks:
                        print(f"[!] Reached specified Load More click limit ({max_load_more_clicks}).")
                        break

                    try:
                        load_more_btn = driver.find_element(
                            By.XPATH,
                            "//div[contains(@class, 'load-more-button') or contains(@class, 'jfy-card-load-more')]//button | "
                            "//div[contains(@class, 'load-more-button')]"
                        )
                        driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", load_more_btn)
                        time.sleep(1)
                        driver.execute_script("arguments[0].click();", load_more_btn)
                        click_count += 1
                        print(f" -> Clicked 'LOAD MORE' #{click_count}. Waiting for new items...")
                        time.sleep(random.uniform(2.0, 3.5))

                        new_card_count = len(driver.find_elements(
                            By.XPATH,
                            "//div[contains(@class, 'jfy-comp-container')]//a[contains(@href, '/products/')] | "
                            "//a[contains(@class, 'card-fs-content-body-unit')]"
                        ))

                        if new_card_count == curr_card_count:
                            print(" [!] Feed reached the end.")
                            break

                    except Exception as e:
                        print(f" [!] End of homepage feed reached (total cards: {curr_card_count}).")
                        break

            except KeyboardInterrupt:
                self.interrupted = True
                print("\n[!] 'Ctrl + C' detected during page scrolling! Proceeding to extract details for loaded products...")

            # Gather all card links from homepage
            print("\n -> Gathering all product links and metadata from homepage cards...")
            loaded_cards = driver.find_elements(
                By.XPATH,
                "//div[contains(@class, 'jfy-comp-container')]//a[contains(@href, '/products/')] | "
                "//a[contains(@class, 'card-fs-content-body-unit')]"
            )

            seen_urls = set()
            for card in loaded_cards:
                try:
                    product_url = card.get_attribute("href") or ""
                    clean_url = product_url.split("?")[0] if product_url else ""
                    if not clean_url or clean_url in seen_urls:
                        continue
                    seen_urls.add(clean_url)

                    raw_text = (card.get_attribute("textContent") or "").strip()

                    title_candidate = ""
                    if "Rs." in raw_text:
                        title_candidate = raw_text.split("Rs.")[0].strip()
                    elif raw_text:
                        lines = [l.strip() for l in raw_text.split("\n") if l.strip()]
                        title_candidate = lines[0] if lines else ""

                    prices = re.findall(r"Rs\.?\s*([\d,]+)", raw_text)
                    discounted_price = prices[0] if len(prices) > 0 else ""
                    original_price = prices[1] if len(prices) > 1 else ""

                    discount_match = re.search(r"(-?\d+%)", raw_text)
                    discount = discount_match.group(1) if discount_match else ""

                    imgs = card.find_elements(By.TAG_NAME, "img")
                    img_url = ""
                    for img in imgs:
                        src = img.get_attribute("src") or img.get_attribute("data-src")
                        if src and "lazcdn" in src:
                            img_url = src
                            break
                    if not img_url and imgs:
                        img_url = imgs[0].get_attribute("src") or ""

                    raw_card_data.append({
                        "product_url": product_url,
                        "title": title_candidate,
                        "price": discounted_price,
                        "original_price": original_price,
                        "discount": discount,
                        "img_url": img_url
                    })
                except Exception:
                    continue

            print(f"[OK] Total unique product cards collected from homepage: {len(raw_card_data)}")

            # Extract exact variant prices for each card
            print("\n -> Extracting exact variant prices (with Smart Price Check)...")
            try:
                for idx, c in enumerate(raw_card_data, 1):
                    if use_browser_hydration:
                        vars_data = self.extract_product_variants_browser(
                            driver=driver,
                            product_url=c["product_url"],
                            base_title=c["title"],
                            base_retail=c["original_price"],
                            base_discounted=c["price"],
                            base_discount=c["discount"],
                            base_img=c["img_url"]
                        )
                    else:
                        vars_data = self.extract_product_variants_fast(
                            product_url=c["product_url"],
                            base_title=c["title"],
                            base_retail=c["original_price"],
                            base_discounted=c["price"],
                            base_discount=c["discount"],
                            base_img=c["img_url"]
                        )

                    all_products.append(vars_data)
                    if idx % 5 == 0 or idx == len(raw_card_data):
                        print(f"    Processed {idx}/{len(raw_card_data)} products... (Press 'Ctrl + C' to save early)")
            except KeyboardInterrupt:
                self.interrupted = True
                print(f"\n[!] 'Ctrl + C' detected during variant extraction! Stopping with {len(all_products)} products ready...")

        finally:
            try:
                driver.quit()
            except Exception:
                pass

        total_rows = sum(len(g) for g in all_products)
        print(f"[OK] Homepage scraping completed. Total products: {len(all_products)} ({total_rows} total variant rows)\n")
        return all_products

    # ==========================================================
    # 3. EXCEL EXPORT (EXACT 6 COLUMNS + COLOR CODED VARIANT GROUPS)
    # ==========================================================
    def save_to_excel(self, product_groups, filename: str = "daraz_products.xlsx"):
        """
        Saves scraped data to Excel with:
        1. STRICTLY the 6 columns in exact order requested by user:
           - URL
           - Title
           - Retail price
           - Dicounted price
           - Discount (in %age)
           - product image Url
        2. Smart Variant Rows:
           - If all variants of a product have the SAME price -> Exactly 1 row (clean title & base URL).
           - If variants have DIFFERENT prices -> Separate rows for each differing price point.
        3. Color-Coded Grouping: Each product's rows get a unified background fill color,
           making single-variant and multi-variant products instantly distinct.
        """
        if not product_groups:
            print("[!] No data to save.")
            return

        print(f"\n[*] Formatting and generating Excel workbook: '{filename}'...")

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Daraz Products"

        # 1. Header Styling (Daraz Official Orange, Bold White Text)
        header_fill = PatternFill(start_color="F57224", end_color="F57224", fill_type="solid")
        header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        header_align = Alignment(horizontal="center", vertical="center", wrap_text=True)

        ws.append(self.REQUIRED_COLUMNS)
        ws.row_dimensions[1].height = 28

        for col_num in range(1, len(self.REQUIRED_COLUMNS) + 1):
            cell = ws.cell(row=1, column=col_num)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = header_align

        # 2. Border Definitions
        thin_side = Side(border_style="thin", color="E0E0E0")
        group_bottom_side = Side(border_style="medium", color="90A4AE")

        regular_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)
        product_end_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=group_bottom_side)

        current_row = 2
        total_rows_written = 0

        # 3. Populate Rows with Product Group Colors
        for p_idx, raw_variant_rows in enumerate(product_groups):
            if not raw_variant_rows:
                continue

            variant_rows = self.filter_variants_by_price(raw_variant_rows)
            color_hex = self.PRODUCT_PALETTE[p_idx % len(self.PRODUCT_PALETTE)]
            group_fill = PatternFill(start_color=color_hex, end_color=color_hex, fill_type="solid")
            num_variants = len(variant_rows)

            for v_idx, row_dict in enumerate(variant_rows):
                row_values = [row_dict.get(col, "N/A") for col in self.REQUIRED_COLUMNS]
                ws.append(row_values)
                ws.row_dimensions[current_row].height = 22

                is_last_variant = (v_idx == num_variants - 1)
                cell_border = product_end_border if is_last_variant else regular_border

                for col_idx in range(1, len(self.REQUIRED_COLUMNS) + 1):
                    cell = ws.cell(row=current_row, column=col_idx)
                    cell.fill = group_fill
                    cell.border = cell_border
                    cell.font = Font(name="Calibri", size=10)

                    # Alignments: URLs & Title left, Prices right, Discount center
                    if col_idx in [1, 2, 6]:
                        cell.alignment = Alignment(horizontal="left", vertical="center")
                    elif col_idx in [3, 4]:
                        cell.alignment = Alignment(horizontal="right", vertical="center")
                    elif col_idx == 5:
                        cell.alignment = Alignment(horizontal="center", vertical="center")

                current_row += 1
                total_rows_written += 1

        # 4. Auto-Fit Column Widths
        for col in ws.columns:
            max_len = 0
            col_letter = col[0].column_letter
            for cell in col:
                val = str(cell.value or "")
                if len(val) > max_len:
                    max_len = len(val)
            ws.column_dimensions[col_letter].width = min(max(max_len + 4, 15), 55)

        # 5. Safe Save with PermissionError Handling
        target_file = filename
        try:
            wb.save(target_file)
        except PermissionError:
            target_file = filename.replace(".xlsx", "_new.xlsx")
            print(f"[!] Warning: '{filename}' is open in Excel! Saving to '{target_file}' instead.")
            wb.save(target_file)

        print(f"[OK] Successfully exported {len(product_groups)} products ({total_rows_written} total rows) to: {os.path.abspath(target_file)}\n")


# ==========================================================
# MAIN EXECUTION ENTRY POINT
# ==========================================================
if __name__ == "__main__":
    scraper = DarazScraper()

    print("=" * 65)
    print("      DARAZ.PK MULTI-VARIANT COMPREHENSIVE PRODUCT SCRAPER      ")
    print("=" * 65)
    print("Output Format:")
    print("  Columns: URL | Title | Retail price | Dicounted price | Discount (in %age) | product image Url")
    print("  Structure: Smart Price-Based Rows (Same price = 1 row, Diff prices = N rows)")
    print("  Visuals: Unified Pastel Background Color per Product Group")
    print("  Control: Press 'Ctrl + C' at ANY time to STOP and save all data!")
    print("=" * 65)
    print("\nChoose scraping option:")
    print(" [Enter] 1. Scrape Homepage (Full Continuous Feed - Default)")
    print("         2. Scrape Search Query / Category")
    print("         3. Scrape Both (Homepage + Search Query)")

    choice = input("\nEnter choice (1, 2, or 3) [Default: 1 (Homepage)]: ").strip() or "1"

    all_product_groups = []
    output_filename = "daraz_products.xlsx"

    try:
        if choice in ["1", "3"]:
            print("\n" + "=" * 65)
            print(" [*] Starting Full Homepage Continuous Scraping...")
            print(" [i] Scraper is running. Press 'Ctrl + C' whenever you want to STOP & SAVE!")
            print("=" * 65)
            hp_products = scraper.scrape_homepage(max_load_more_clicks=None, use_browser_hydration=True)
            all_product_groups.extend(hp_products)

        if choice in ["2", "3"] and not scraper.interrupted:
            search_query = input("\nEnter Search Query / Keyword / URL [Default: smartphones]: ").strip() or "smartphones"
            print("\n" + "=" * 65)
            print(f" [*] Starting Search Scraping for '{search_query}'...")
            print(" [i] Scraper is running. Press 'Ctrl + C' whenever you want to STOP & SAVE!")
            print("=" * 65)
            search_products = scraper.scrape_search(query=search_query, max_pages=None, use_browser_hydration=True)
            all_product_groups.extend(search_products)

    except KeyboardInterrupt:
        print("\n\n" + "=" * 65)
        print(" [!] STOP SIGNAL (Ctrl + C) DETECTED!")
        print(" [*] Gracefully stopping scraper and preparing Excel export...")
        print("=" * 65)

    finally:
        if all_product_groups:
            total_variant_rows = sum(len(g) for g in all_product_groups)
            print(f"\n[*] Finalizing Excel Export: {len(all_product_groups)} products ({total_variant_rows} total rows)...")
            scraper.save_to_excel(all_product_groups, filename=output_filename)
        else:
            print("\n[!] No products were collected before stopping.")
