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
    products, seen, pages, errors = [], set(), 0, []
    store_id=53494
    for page in range(1, 31):
        try:
            data=get("https://apigateway.okala.com/api/carousel/v4/offers/highest-discount",
                     {"storeId":store_id,"take":100,"page":page}).json()
            rows=data.get("entities") or []; pages+=1
            for x in rows:
                old=round(float(x.get("price") or 0)/10); new=round(float(x.get("okPrice") or 0)/10)
                p=normalize(x.get("name"),old,new,"اکالا",f"https://www.okala.com/product/{x.get('productId') or x.get('id')}?storeId={store_id}")
                if p and p['name'] not in seen: seen.add(p['name']); products.append(p)
            if progress: progress(products, pages, errors)
            if not rows or page >= int(data.get("totalPages") or 1): break
            time.sleep(.12)
        except Exception as e:
            errors.append(str(e)); break
    return products, pages, errors


def collect_etka(progress=None):
    products, seen, pages, errors = [], set(), 0, []
    endpoint="https://etkala.ir/wp-json/wc/store/v1/products"
    for page in range(1, 501):
        try:
            r=get(endpoint,{"on_sale":"true","per_page":100,"page":page})
            rows=r.json(); pages+=1
            if not isinstance(rows,list): raise ValueError("پاسخ فروشگاه ساختار مورد انتظار را ندارد")
            for x in rows:
                prices=x.get("prices") or {}
                old=prices.get("regular_price") or x.get("regular_price") or x.get("regularPrice")
                new=prices.get("sale_price") or x.get("sale_price") or x.get("salePrice") or prices.get("price")
                p=normalize(x.get("name") or x.get("title"),old,new,"اتکا",x.get("permalink") or x.get("url") or x.get("link") or "")
                if p and p['name'] not in seen: seen.add(p['name']); products.append(p)
            if progress: progress(products, pages, errors)
            if len(rows)<100: break
            time.sleep(.15)
        except Exception as e:
            errors.append(str(e)); break
    return products, pages, errors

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
