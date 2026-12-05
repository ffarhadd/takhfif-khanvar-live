#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""جمع‌آوری سمت سرور و نمایش تحت وب تخفیف‌خانوار."""
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from pathlib import Path
from datetime import datetime, timezone
from threading import Lock
import json, re, time, os
from bs4 import BeautifulSoup
import requests

ROOT = Path(__file__).resolve().parent
INDEX = ROOT / "index.html"
TIMEOUT = 12
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; TakhfifKhanvar/2.0)", "Accept": "text/html,application/json,*/*"}
LOCKS = {key: Lock() for key in ("ofogh", "shahrvand", "okala", "etka")}

# فهرست دسته‌های شهروند از نسخهٔ قبلی برنامه استخراج شده است.
SOURCE_HTML = (ROOT / "index.html").read_text(encoding="utf-8")
m = re.search(r'var SHAH_CATS\s*=\s*\[(.*?)\];', SOURCE_HTML, re.S)
SHAH_CATS = re.findall(r'"(https://www\.shahrvand\.ir[^\"]+)"', m.group(1)) if m else []


def digits(s):
    s = str(s or "")
    trans = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    s = s.translate(trans).replace("٬", "").replace(",", "").replace("٫", ".")
    nums = re.sub(r"[^0-9]", "", s)
    return int(nums) if nums else 0


def normalize(name, old, new, store, url=""):
    name = re.sub(r"\s+", " ", str(name or "")).strip()
    old, new = digits(old), digits(new)
    if not name or not old or not new or new >= old:
        return None
    discount = round((old-new)*100/old)
    if not 0 < discount < 100:
        return None
    return {"name": name, "oldPrice": old, "newPrice": new, "discount": discount,
            "source": store, "productUrl": url or ""}


def get(url, params=None):
    r = requests.get(url, params=params, headers=HEADERS, timeout=TIMEOUT)
    r.raise_for_status()
    return r


def collect_ofogh(progress=None):
    roots = ["https://shop.okcs.com/special-discounts"] + [
        "https://shop.okcs.com/group/" + x for x in
        ["beverage-offer", "grocery1401", "kalabarg", "sanitary-cleaning1401", "special-offer"]]
    products, seen, pages, errors = [], set(), 0, []
    for root in roots:
        for page in range(1, 9):
            try:
                soup = BeautifulSoup(get(root, {"page": page}).text, "html.parser")
                pages += 1
                cards = soup.select(".promotion, div.promotion, [class*=promotion]")
                batch=[]
                for c in cards:
                    a=c.select_one('a[href*="/products/"]')
                    title=c.select_one(".promotion__title, [class*=promotion__title]")
                    old=c.select_one(".promotion__prev-price span, [class*=prev-price] span")
                    new=c.select_one(".promotion__price span, [class*=promotion__price] span")
                    p=normalize(title.get_text(" ",strip=True) if title else "", old.get_text(" ",strip=True) if old else "", new.get_text(" ",strip=True) if new else "", "افق کوروش", a.get("href","") if a else "")
                    if p: batch.append(p)
                for p in batch:
                    key=p['name']
                    if key not in seen: seen.add(key); products.append(p)
                if progress: progress(products, pages, errors)
                if not batch: break
                time.sleep(.15)
            except Exception as e:
                errors.append(f"{root} صفحه {page}: {e}")
                break
    return products, pages, errors


def collect_shahrvand(progress=None):
    products, seen, pages, errors = [], set(), 0, []
    for cat in SHAH_CATS:
        for page in range(1, 9):
            try:
                url = cat + ("&" if "?" in cat else "?") + f"pagesize[]={100}&orderd[]=orderd-discount&page[]={page}&ajax=ok"
                soup=BeautifulSoup(get(url).text,"html.parser"); pages+=1
                cards=soup.select("a.title")
                batch=[]
                for a in cards:
                    wrap=a.find_parent("div",class_="product") or a.parent
                    old=wrap.select_one(".old_price span") if wrap else None
                    new=wrap.select_one(".new_price") if wrap else None
                    p=normalize(a.get_text(" ",strip=True), old.get_text(" ",strip=True) if old else "", new.get_text(" ",strip=True) if new else "", "شهروند", a.get("href", ""))
                    if p: batch.append(p)
                for p in batch:
                    key=p['name']
                    if key not in seen: seen.add(key); products.append(p)
                if progress: progress(products, pages, errors)
                if len(cards)<100: break
                time.sleep(.1)
            except Exception as e:
                errors.append(f"{cat} صفحه {page}: {e}"); break
    return products, pages, errors


def collect_okala(progress=None):
    """برداشت اکالا مطابق مسیرها و ساختار پاسخ نسخه اندرویدی."""
    import uuid
    from urllib.parse import quote

    api = "https://apigateway.okala.com/api"
    site = "https://www.okala.com/"
    area = os.environ.get("OKALA_AREA", "مرکز تهران").strip() or "مرکز تهران"
    headers = {
        **HEADERS,
        "Accept": "application/json",
        "Accept-Language": "fa-IR,fa;q=0.9,en;q=0.8",
        "Origin": "https://www.okala.com",
        "Referer": site,
        "source": "okala",
        "ui-version": "2.0",
        "x-user-unique-id": str(uuid.uuid4()),
    }

    def api_get(path, params=None):
        response = requests.get(
            api + path, params=params, headers=headers, timeout=25
        )
        response.raise_for_status()
        body = response.json()
        if body.get("success") is False or body.get("isSuccess") is False:
            raise ValueError(
                str(body.get("errorMessage") or body.get("message") or "پاسخ ناموفق از اکالا")
            )
        return body

    def product_name(item):
        preferred = (
            "productname", "product_name", "producttitle", "product_title",
            "maintitle", "main_title", "title", "name", "displayname",
            "display_name", "persianname", "persian_name", "faname",
            "fa_name", "label", "seotitle", "seo_title", "caption",
        )
        nested = {
            "product", "productinfo", "product_info", "productdetail",
            "product_detail", "detail", "details", "data", "item",
            "attributes", "specifications",
        }
        candidates = []

        def visit(obj, depth=0):
            if depth > 5 or not isinstance(obj, dict):
                return
            keys = list(obj.keys())
            for wanted in preferred:
                key = next((k for k in keys if str(k).lower() == wanted), None)
                if key is not None and isinstance(obj.get(key), str):
                    candidates.append(obj[key])
            for key, value in obj.items():
                if str(key).lower() not in nested or depth >= 5:
                    continue
                if isinstance(value, dict):
                    visit(value, depth + 1)
                elif isinstance(value, list) and depth < 4:
                    for child in value:
                        if isinstance(child, dict):
                            visit(child, depth + 1)

        visit(item)
        invalid = {
            "ناموجود", "موجود نیست", "موجودی ندارد", "نامشخص",
            "بدون نام", "نام کالا", "کالا", "محصول", "محصول ناموجود",
            "unavailable", "not available", "out of stock", "null",
            "undefined", "n/a",
        }
        for candidate in candidates:
            name = re.sub(r"\\s+", " ", str(candidate or "")).strip()
            lowered = name.lower()
            if (
                2 <= len(name) <= 220
                and lowered not in invalid
                and "ناموجود" not in name
                and "موجود نیست" not in name
                and "not available" not in lowered
                and "out of stock" not in lowered
                and not all(ch.isdigit() or ch.isspace() or ch in ",٬.-٪%" for ch in name)
            ):
                return name
        return ""

    def product_url(row, product_id):
        for key in ("productUrl", "url", "link", "webUrl", "slug"):
            value = str(row.get(key) or "").strip()
            if not value or value == "null":
                continue
            if value.startswith(("https://", "http://")):
                return value
            if value.startswith("/"):
                return site.rstrip("/") + value
        return f"{site}product/{product_id}" if product_id else site

    products, seen, pages, errors = [], set(), 0, []
    try:
        if progress:
            progress(products, pages, errors)

        # تعیین شهر تهران و تبدیل نام محدوده به مختصات، همانند برنامه اندروید
        cities_body = api_get("/voyager/C/Location/GetCitiesForReact")
        cities = cities_body.get("data") or []
        tehran = next(
            (
                city for city in cities
                if isinstance(city, dict)
                and str(city.get("name") or "").replace("ي", "ی").replace("ك", "ک").strip() == "تهران"
            ),
            None,
        )
        if not tehran:
            raise ValueError("شهر تهران در فهرست مکان‌یابی اکالا پیدا نشد.")

        location = api_get(
            "/parsimap/forward",
            {
                "searchText": area,
                "district": tehran.get("name", "تهران"),
                "onlyInDistrict": "false",
            },
        )
        candidates = location.get("results") or []
        if location.get("status") != "OK" or not candidates:
            raise ValueError(f"محدوده «{area}» در اکالا پیدا نشد.")
        center = ((candidates[0].get("geo_location") or {}).get("center") or {})
        lat, lon = center.get("lat"), center.get("lng")
        if lat is None or lon is None:
            raise ValueError("مختصات محدوده از اکالا دریافت نشد.")

        if progress:
            progress(products, pages, errors)
        nearby = api_get(
            "/opex/v4/stores/nearby",
            {"latitude": str(lat), "longitude": str(lon)},
        )
        store_rows = ((nearby.get("data") or {}).get("stores") or [])
        selected_store = None
        for store in store_rows:
            if not isinstance(store, dict):
                continue
            closed = ((store.get("earliestSlot") or {}).get("isClosed", False))
            if not closed:
                candidate_id = store.get("storeId")
                if candidate_id:
                    selected_store = candidate_id
                    break
        if not selected_store:
            raise ValueError(f"فروشگاه فعال اکالا برای محدوده «{area}» پیدا نشد.")

        category_body = api_get(
            "/unicorn/v3/categories/nearby",
            {"sId": str(selected_store), "ch": "false"},
        )
        category_rows = ((category_body.get("data") or {}).get("categories") or [])
        eligible = [
            category for category in category_rows
            if isinstance(category, dict)
            and str(category.get("latinName") or "").strip()
            and str(category.get("latinName") or "").lower() != "tobacco"
        ]
        if not eligible:
            raise ValueError("فهرست دسته‌بندی‌های اکالا خالی است.")

        total_categories = len(eligible)
        for category in eligible:
            slug = str(category.get("latinName") or "").strip()
            title = str(category.get("name") or slug)
            body = api_get(
                f"/unicorn/v2/products/store/{quote(str(selected_store), safe='')}",
                {"slug": slug, "Sort": "2"},
            )
            rows = body.get("data") or []
            if not isinstance(rows, list):
                raise ValueError(f"ساختار کالاهای دسته «{title}» معتبر نیست.")
            pages += 1
            for row in rows:
                if not isinstance(row, dict):
                    continue
                name = product_name(row)
                product_id = row.get("id") or row.get("productId")
                try:
                    old_rial = float(row.get("price") or 0)
                    new_rial = float(row.get("okPrice") or 0)
                except (TypeError, ValueError):
                    continue
                old_toman, new_toman = int(old_rial / 10), int(new_rial / 10)
                discount_reported = digits(row.get("discountPercent"))
                has_quantity = row.get("hasQuantity")
                if has_quantity is None:
                    has_quantity = digits(row.get("quantity")) > 0
                if (
                    not name or not product_id or old_toman <= new_toman or new_toman <= 0
                    or not has_quantity or row.get("supplyStatus") == 2
                ):
                    continue
                product = normalize(
                    name, old_toman, new_toman, "اکالا",
                    product_url(row, product_id),
                )
                if not product:
                    continue
                if 1 <= discount_reported <= 99 and abs(discount_reported - product["discount"]) <= 2:
                    product["discount"] = discount_reported
                key = str(product_id)
                if key not in seen:
                    seen.add(key)
                    products.append(product)
            if progress:
                progress(products, pages, errors)
            time.sleep(.08)

        if not products:
            raise ValueError("در دسته‌های بررسی‌شده کالای تخفیف‌دارِ موجود پیدا نشد.")
    except Exception as exc:
        errors.append(str(exc))
    return products, pages, errors

def collect_etka(progress=None):
    """برداشت اتکا مطابق ساختار صفحه‌بندی و داده‌های نسخه اندرویدی."""
    base = "https://etkaline.ir"
    start_url = base + "/search/product-collection%20/760?sortType=2"
    headers = {
        "Accept-Language": "fa-IR,fa;q=0.9,en;q=0.7",
        "Referer": base + "/",
    }

    def request(url):
        response = requests.get(url, headers={**HEADERS, **headers}, timeout=25)
        response.raise_for_status()
        return response.text

    def parse_page(document):
        soup = BeautifulSoup(document, "html.parser")
        script = soup.find("script", id="__NEXT_DATA__")
        if not script or not script.string and not script.get_text(strip=True):
            return None
        raw = script.string or script.get_text()
        payload = json.loads(raw)
        props = (payload.get("props") or {}).get("pageProps") or {}
        search = props.get("search") or {}
        rows = search.get("products")
        if not isinstance(rows, list):
            return None
        return {
            "page": int(search.get("page") or 1),
            "pageCount": max(1, int(search.get("pageCount") or 1)),
            "products": rows,
        }

    def number(value):
        if value is None:
            return 0
        value = str(value).translate(str.maketrans(
            "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"
        ))
        value = value.replace(",", "").replace("٬", "").replace("٪", "").replace("%", "").strip()
        try:
            return int(float(value))
        except (TypeError, ValueError):
            return 0

    def product_from(item):
        name = re.sub(r"\s+", " ", str(item.get("name") or item.get("title") or "")).strip()
        if not 2 <= len(name) <= 220:
            return None
        old = number(item.get("mainPrice"))
        new = number(item.get("offPrice"))
        if old <= 0 or new <= 0 or new >= old:
            return None
        if item.get("isExist") is False or item.get("isEnabled") is False:
            return None
        calculated = (old - new) * 100.0 / old
        reported = number(item.get("offPrecent"))
        discount = round(reported) if reported > 0 and abs(reported - calculated) <= 2 else round(calculated)
        if not 1 <= discount <= 99:
            return None
        url = ""
        for key in ("productUrl", "url", "link", "webUrl", "href"):
            value = str(item.get(key) or "").strip()
            if value and value != "null":
                url = value if value.startswith(("https://", "http://")) else (
                    base + value if value.startswith("/") else ""
                )
                if url:
                    break
        return {
            "name": name, "oldPrice": old, "newPrice": new, "discount": discount,
            "source": "اتکا", "productUrl": url,
        }

    def collect_rows(page_data, output):
        for item in page_data["products"]:
            if not isinstance(item, dict):
                continue
            product = product_from(item)
            if product:
                output.setdefault(product["name"] + "|" + str(product["newPrice"]), product)

    products = {}
    errors = []
    pages = 0
    if progress:
        progress(list(products.values()), pages, errors)
    try:
        first = parse_page(request(start_url))
        if not first:
            raise ValueError("ساختار __NEXT_DATA__ یا فهرست کالاهای اتکالاین پیدا نشد")
        total_pages = min(2000, first["pageCount"])
        collect_rows(first, products)
        pages = 1
        if progress:
            progress(list(products.values()), pages, errors)
        if total_pages > 1:
            page_key = None
            second = None
            for candidate in ("page", "page[]", "pageNumber", "pageIndex", "currentPage", "Page"):
                try:
                    parsed = parse_page(request(start_url + "&" + requests.utils.quote(candidate, safe="") + "=2"))
                    if parsed and parsed["page"] == 2:
                        page_key, second = candidate, parsed
                        break
                except Exception:
                    continue
            if page_key is None:
                raise ValueError("روش صفحه‌بندی اتکالاین شناسایی نشد")
            collect_rows(second, products)
            pages = 2
            if progress:
                progress(list(products.values()), pages, errors)
            for page in range(3, total_pages + 1):
                try:
                    url = start_url + "&" + requests.utils.quote(page_key, safe="") + "=" + str(page)
                    data = parse_page(request(url))
                    if not data or data["page"] != page:
                        raise ValueError("پاسخ صفحه با شماره درخواستی مطابقت ندارد")
                    collect_rows(data, products)
                    pages = page
                except Exception as exc:
                    errors.append(f"صفحه {page}: {exc}")
                if progress:
                    progress(list(products.values()), pages, errors)
                time.sleep(.1)
        if not products:
            raise ValueError("در فهرست اتکالاین کالای تخفیف‌دار معتبر پیدا نشد")
    except Exception as exc:
        errors.append(str(exc))
    return list(products.values()), pages, errors


COLLECTORS={"ofogh":collect_ofogh,"shahrvand":collect_shahrvand,"okala":collect_okala,"etka":collect_etka}
LABELS={"ofogh":"افق کوروش","shahrvand":"شهروند","okala":"اکالا","etka":"اتکا"}

class Handler(SimpleHTTPRequestHandler):
    def __init__(self,*args,**kwargs): super().__init__(*args,directory=str(ROOT),**kwargs)
    def end_headers(self):
        self.send_header("Cache-Control","no-store")
        super().end_headers()
    def do_GET(self):
        path=urlparse(self.path).path
        if path=="/api/health": return self.reply({"ok":True,"service":"collector"})
        if path=="/api/products":
            f=ROOT/"products.json"
            return self.reply(json.loads(f.read_text(encoding="utf-8")) if f.exists() else {"products":[],"updatedAt":None})
        if path=="/": self.path="/index.html"
        return super().do_GET()
    def do_POST(self):
        parsed=urlparse(self.path)
        if parsed.path!="/api/collect": return self.reply({"ok":False,"error":"مسیر نامعتبر است"},404)
        store=(parse_qs(parsed.query).get("store") or [""])[0]
        if store not in COLLECTORS: return self.reply({"ok":False,"error":"فروشگاه ناشناخته است"},400)
        # جلوگیری از اجرای هم‌زمان چند برداشت برای یک فروشگاه
        lock = LOCKS[store]
        if not lock.acquire(blocking=False): return self.reply({"ok":False,"error":"برداشت همین فروشگاه در حال اجراست؛ کمی بعد تلاش کنید"},409)
        try:
            products,pages,errors=COLLECTORS[store]()
            ok=not errors
            result={"ok":ok,"store":store,"storeName":LABELS[store],"pages":pages,"products":products,
                    "count":len(products),"errors":errors[:8],"error":("؛ ".join(errors[:2]) if errors else ""),
                    "updatedAt":datetime.now(timezone.utc).isoformat()}
            # تنها برداشت کامل را به‌عنوان دادهٔ تازه ذخیره می‌کنیم؛ برداشت ناقص به‌عنوان کامل ثبت نمی‌شود.
            if ok:
                f=ROOT/"products.json"
                old=json.loads(f.read_text(encoding="utf-8")) if f.exists() else {"stores":{}}
                old.setdefault("stores",{})[store]=result
                old["updatedAt"]=result["updatedAt"]
                old["products"]=[p for s in old["stores"].values() for p in s.get("products",[])]
                f.write_text(json.dumps(old,ensure_ascii=False,indent=2),encoding="utf-8")
            return self.reply(result)
        except Exception as e:
            return self.reply({"ok":False,"store":store,"pages":0,"products":[],"error":str(e)},500)
        finally: lock.release()
    def reply(self,obj,status=200):
        raw=json.dumps(obj,ensure_ascii=False).encode("utf-8")
        self.send_response(status); self.send_header("Content-Type","application/json; charset=utf-8")
        self.send_header("Content-Length",str(len(raw))); self.end_headers(); self.wfile.write(raw)

if __name__=="__main__":
    port = int(os.environ.get("PORT", "8080"))
    print(f"سامانه روی http://127.0.0.1:{port} اجرا شد")
    print("برای توقف، کلیدهای Ctrl+C را بزنید")
    ThreadingHTTPServer(("0.0.0.0",port),Handler).serve_forever()
