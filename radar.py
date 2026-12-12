#!/usr/bin/env python3
"""Radar de ofertas do DEV & TECH Ofertas.

Lê os canais públicos de referência (página t.me/s/<canal>), filtra o nicho,
junta ofertas repetidas, respeita o limite por hora (super ofertas passam
sempre), escreve o post no padrão do canal e publica pelo bot.

Variáveis de ambiente:
  TELEGRAM_BOT_TOKEN  token do bot (Secret do GitHub)
  SOURCES             canais de referência separados por vírgula (Secret)

Uso:
  python radar.py                      # roda de verdade
  python radar.py --dry-run            # só mostra o que postaria
  python radar.py --dry-run --no-resolve --fixtures pasta/   # teste offline
"""
import argparse, datetime as dt, html, json, os, re, sys, unicodedata
import urllib.parse, urllib.request

BRT = dt.timezone(dt.timedelta(hours=-3))
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
HERE = os.path.dirname(os.path.abspath(__file__))
CFG = json.load(open(os.path.join(HERE, "config.json"), encoding="utf-8"))
# dados pessoais ficam fora do código (Secrets): lista de peças dos alertas e ID do Telegram
try:
    CFG["alerts"] = json.loads(os.environ.get("ALERTS") or "[]")
except ValueError:
    CFG["alerts"] = []


# ---------- utilidades ----------

def fetch(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "pt-BR"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.geturl(), r.read().decode("utf-8", "replace")


def channel_html(name, fixtures):
    if fixtures:
        return open(os.path.join(fixtures, f"{name}.html"), encoding="utf-8").read()
    return fetch(f"https://t.me/s/{name}")[1]


def strip_emoji(s):
    return "".join(ch for ch in s if unicodedata.category(ch)[0] in "LNPZ" or ch in "\"'+-/.,:%()&$!").strip()


def norm_key(title):
    t = unicodedata.normalize("NFKD", title.lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    words = [w for w in re.findall(r"[a-z0-9]+", t) if len(w) > 1]
    return " ".join(words[:6])


STOP = {"de", "do", "da", "com", "para", "pra", "e", "em", "the", "preto", "branco", "novo", "original", "oficial", "loja", "ml"}


def words(title):
    t = unicodedata.normalize("NFKD", title.lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return {w for w in re.findall(r"[a-z0-9]+", t) if len(w) > 1 and w not in STOP}


def similar(a, b, limit=0.5):
    """Mesmo produto com títulos diferentes (ex.: 'Water Cooler Gamdias Chione E4 360mm')."""
    return bool(a and b) and len(a & b) / len(a | b) >= limit


def money(s):
    if re.search(r"\.\d{4}", s):          # "1.0939": separador de milhar errado
        return float("inf")
    return float(s.replace(".", "").replace(",", "."))


def fmt_money(v):
    s = f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return s[:-3] if s.endswith(",00") else s


# ---------- leitura dos canais ----------

def parse_channel(page, name):
    posts = []
    for b in page.split('class="tgme_widget_message_wrap')[1:]:
        pid = re.search(r'data-post="([^"]+)"', b)
        tm = re.search(r'datetime="([^"]+)"', b)
        body = re.search(r'tgme_widget_message_text[^>]*>(.*?)</div>', b, re.S)
        if not (pid and tm and body):
            continue
        raw = body.group(1)
        links = re.findall(r'href="([^"]+)"', raw)
        text = html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"<br\s*/?>", "\n", raw)))
        links += re.findall(r"https?://\S+", text)
        posts.append({
            "id": pid.group(1), "source": name, "text": text,
            "time": dt.datetime.fromisoformat(tm.group(1)).astimezone(BRT),
            "links": list(dict.fromkeys(l for l in links if l.startswith("http"))),
        })
    return posts


def category(text):
    for tag, rx in CFG["categories"]:
        if re.search(rx, text, re.I):
            return tag
    return None


def extract(post):
    """Tira do post de referência só os FATOS: produto, preço, cupom e link."""
    lines = [strip_emoji(l) for l in post["text"].split("\n")]
    lines = [l for l in lines if re.search(r"[A-Za-zÀ-ú]{3}", l)]
    if not lines:
        return None
    def cat_ok(l, i):
        c = category(" ".join(l.split()[:4])) or category(l)
        return c and (c != "cupom" or i == 0)     # cupom só vale se for o assunto do post
    first = next((l for i, l in enumerate(lines[:3]) if cat_ok(l, i)), lines[0])
    title = re.sub(r"^(ALERTA( de)?|OFERTA|PROMO(ÇÃO)?)\W*", "", first, flags=re.I).strip(" -:|")
    title = re.split(r",?\s*Vendido por|\s+-\s+Envio do Brasil|,?\s*Loja Oficial .* no ML", title, flags=re.I)[0].strip(" ,-")
    if re.match(r"R\$\s*\d", title):
        return None
    if len(title) < 6:
        return None
    t = post["text"]
    old = price = None
    m = re.search(r"De\s*R\$\s*([\d.]+(?:,\d{2})?)\s*por\s*R\$\s*([\d.]+(?:,\d{2})?)", t, re.I)
    if m:
        old, price = money(m.group(1)), money(m.group(2))
    else:
        m = re.search(r"R\$\s*([\d.]+(?:,\d{2})?)", t)
        if m:
            price = money(m.group(1))
    # preço "de" com erro de digitação (ex.: "De R$ 1.0939 por R$ 569") ou que não faz sentido: descarta
    if old and (old <= (price or 0) or (price and old > price * 3)):
        old = None
    pix = bool(price and re.search(r"pix", t, re.I))
    coupons = []
    for line in t.split("\n"):
        if re.search(r"cupo", line, re.I):
            for c in re.findall(r"\b[A-Z0-9]{4,}\b", line):
                if re.search(r"[A-Z]", c) and c not in ("CUPOM", "LINK", "PIX", "APP", "OFF") and c not in coupons:
                    coupons.append(c)
    off = re.search(r"(\d{1,2})\s*%\s*OFF", t, re.I)
    return {
        "title": title[:120], "key": norm_key(title), "words": words(title), "price": price, "old": old,
        "pix": pix, "coupons": coupons[:2], "pct_off": int(off.group(1)) if off else None,
        # o tipo do produto vem no começo do título ("Air Cooler ... para processador")
        "tag": tag if (tag := category(" ".join(title.split()[:4])) or category(title)) != "cupom" or title == lines[0] else None,
    }


# ---------- link da loja ----------

def store_of(url):
    host = urllib.parse.urlparse(url).netloc.lower()
    for dom, name in CFG["stores"].items():
        if host == dom or host.endswith("." + dom):
            return dom, name
    return None, None


def clean_store_url(url):
    """Tira rastreio e afiliado de terceiros; devolve link limpo da loja."""
    p = urllib.parse.urlparse(url)
    dom, _ = store_of(url)
    if dom == "amazon.com.br":
        asin = re.search(r"/(?:dp|gp/product)/([A-Z0-9]{10})", p.path)
        return f"https://www.amazon.com.br/dp/{asin.group(1)}" if asin else None
    if dom in ("mercadolivre.com.br", "mercadolibre.com"):
        if "/social/" in p.path and not re.search(r"MLB-?\d+", url):
            return None  # vitrine do afiliado deles, não é produto
        item = re.search(r"(MLB-?\d{6,})", url)
        if "/p/" in p.path or item or "cupo" in p.path:
            return urllib.parse.urlunparse((p.scheme, p.netloc, p.path, "", "", ""))
        return None
    return urllib.parse.urlunparse((p.scheme, p.netloc, p.path, "", "", ""))


PRODUCT = re.compile(
    r"/p/MLB\d+|MLB-?\d{6,}|/dp/[A-Z0-9]{10}|kabum\.com\.br/produto/\d+|terabyteshop\.com\.br/produto/"
    r"|-i\.\d+\.\d+|shopee\.com\.br/(?:product|[\w.-]+)/\d+/\d+|aliexpress\.com/item/\d+"
    r"|magazineluiza\.com\.br/.+/p/|pichau\.com\.br/[\w-]{15,}$", re.I)


def _store_urls(page):
    hosts = "|".join(re.escape(d) for d in CFG["stores"])
    return re.findall(r'https?://(?:[a-z0-9-]+\.)*(?:' + hosts + r')(?:/[^"\'\s<>\\]*)?', page)


GENERIC = {"placa", "video", "mae", "monitor", "gamer", "notebook", "teclado", "mouse", "headset", "fone", "ouvido",
           "sem", "fio", "cadeira", "mesa", "console", "processador", "memoria", "ram", "ssd", "water", "cooler", "air",
           "smart", "tv", "kit", "fan", "fans", "gabinete", "fonte", "mecanico", "wireless", "gaming", "portatil",
           "controle", "cupom", "pc", "amd", "nvidia", "geforce", "radeon", "intel", "core", "bundle", "lan", "usb"}


def key_tokens(title):
    """Marca/modelo: as primeiras palavras que não são genéricas (ex.: 'msi', 'b550m')."""
    t = unicodedata.normalize("NFKD", title.lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    toks = [w for w in re.findall(r"[a-z0-9]+", t) if len(w) > 1 and w not in STOP and w not in GENERIC]
    return toks[:2]


def page_photo(page, raw):
    """Foto do produto escolhido, tirada da página onde o link foi achado (ex.: vitrine do ML).
    Só usa a og:image se ela aparecer perto do link do produto: assim a foto é do produto certo."""
    m = re.search(r'property=["\']og:image["\']\s+content=["\']([^"\']+)', page) or \
        re.search(r'content=["\']([^"\']+)["\']\s+property=["\']og:image', page)
    if not m:
        return None
    img = html.unescape(m.group(1))
    key = re.search(r"(\d{5,}-ML[AB]\d+)", img)
    pos = page.find(raw.split("?")[0][-60:])
    if not key or pos < 0:
        return None
    near = [i.start() for i in re.finditer(re.escape(key.group(1)), page)]
    if not any(abs(i - pos) < 15000 for i in near):
        return None
    return re.sub(r"\.webp$", ".jpg", img)    # Telegram aceita melhor jpg


def resolve(links, title="", allow_generic=False):
    """Abre os links do post e escolhe o link certo:
    - produto: o slug precisa conter a marca/modelo do título (senão pula; melhor sem post que post errado);
      link sem nome no endereço (ex.: /dp/ID) só vale se for o destino direto do link curto;
    - cupom: só página que não é de produto."""
    tw, keys = words(title), key_tokens(title)
    best, best_score, best_img = None, -1.0, None
    for link in links:
        if re.search(r"t\.me/|youtu", link):
            continue
        try:
            final, page = fetch(link)
        except Exception:
            continue
        found = ([final] if store_of(final)[0] else []) + [html.unescape(u) for u in _store_urls(page)]
        for raw in found:
            if not store_of(raw)[0]:
                continue
            is_prod = bool(PRODUCT.search(raw))
            if allow_generic:                       # cupom
                if is_prod:
                    continue
                url = clean_store_url(raw)
                score = 1.0 if raw == final else 0.5
            else:
                if not is_prod:
                    continue
                url = clean_store_url(raw)
                if not url:
                    continue
                slug = words(urllib.parse.unquote(urllib.parse.urlparse(url).path).replace("-", " "))
                # endereço "com nome" = pelo menos 3 palavras de letras (ex.: /placa-mae-msi-b550m...);
                # Shopee /loja/123/456 e Amazon /dp/ID não têm nome
                alpha = [w for w in slug if re.fullmatch(r"[a-z]{3,}", w) and w not in {"produto", "item", "html"}]
                slug_has_name = len(alpha) >= 3
                if slug_has_name:
                    if keys and not all(k in slug for k in keys[:1]):
                        continue                    # marca diferente: produto errado
                    score = len(tw & slug) / max(len(tw), 1) + 1.0
                elif raw == final:
                    score = 0.9                     # link curto levou direto a um produto sem nome no endereço
                else:
                    continue
            if url and score > best_score:
                best, best_score = url, score
                best_img = page_photo(page, raw)
    if not best:
        return None, None, None
    return best, store_of(best)[1], best_img


def affiliate(url):
    # TODO: quando os programas aprovarem, trocar aqui pelo link de afiliado nosso.
    return url


# ---------- o nosso canal ----------

def our_state(fixtures):
    try:
        posts = parse_channel(channel_html(CFG["our_channel"], fixtures), CFG["our_channel"])
    except Exception:
        posts = []
    now = dt.datetime.now(BRT)
    last_hour = sum(1 for p in posts if now - p["time"] < dt.timedelta(hours=1) and "R$" in p["text"])
    posted = []
    for p in posts:
        lines = [strip_emoji(l) for l in p["text"].split("\n") if re.search(r"[A-Za-z]{3}", l)]
        lines = [l for l in lines if not re.match(r"SUPER OFERTA\W*$", l, re.I)]
        if lines:
            posted.append(words(lines[0]))
    return last_hour, posted


# ---------- escolha e post ----------

def is_super(o):
    if o.get("tag") == "cupom":
        return False
    # desconto real ("De R$ X por R$ Y") acima do limite passa do teto por hora
    pct = CFG.get("super_discount_pct")
    if pct and o["old"] and o["price"] and o["price"] <= o["old"] * (1 - pct / 100):
        return True
    for s in CFG["super_offers"]:
        if o["price"] and re.search(s["match"], o["title"], re.I) and o["price"] <= s["max_price"]:
            return True
    return False


def score(o):
    disc = 0
    if o["old"] and o["price"] and o["old"] > o["price"]:
        disc = 100 * (1 - o["price"] / o["old"])
    elif o["pct_off"]:
        disc = o["pct_off"]
    # hardware pesa mais que desconto: um R$ 19 com 50% OFF não passa na frente de um processador
    prio = CFG["priority"]
    bonus = 4 * (len(prio) - prio.index(o["tag"])) if o["tag"] in prio else 0
    return min(disc, 50) * 0.3 + bonus


def compose(o):
    e = html.escape
    lines = []
    if o["super"]:
        lines.append("🚨 <b>SUPER OFERTA</b>")
    lines.append(f"🔥 <b>{e(o['title'])}</b>")
    lines.append("")
    if o["price"] and o["tag"] != "cupom":
        p = f"💰 <b>R$ {fmt_money(o['price'])}</b>" + (" no PIX" if o["pix"] else "")
        if o["old"]:
            p += f" (era R$ {fmt_money(o['old'])})"
        lines.append(p)
    if o["coupons"]:
        lines.append("🎟️ Cupom: " + " ou ".join(f"<code>{e(c)}</code>" for c in o["coupons"]))
    if o["store"]:
        lines.append(f"🏪 {e(o['store'])}")
    lines.append("")
    lines.append(f"👉 {e(o['url'])}")
    lines.append("")
    tags = [f"#{o['tag']}"] if o["tag"] else []
    if CFG["affiliate_enabled"]:
        tags.append("#anuncio")
    lines.append(" ".join(tags))
    return "\n".join(lines).strip()


ALERTS_FILE = os.path.join(HERE, "alerts_seen.json")


def check_alerts(posts, token, chat_id, dry, no_resolve):
    """Avisa no privado quando aparece oferta das placas que o dono quer comprar."""
    if not CFG.get("alerts"):
        return
    try:
        seen = json.load(open(ALERTS_FILE))
    except Exception:
        seen = []
    for p in posts:
        hit = next((a for a in CFG["alerts"] if re.search(a["match"], p["text"], re.I)), None)
        if not hit or p["id"] in seen:
            continue
        o = extract(p) or {"title": p["text"].split("\n")[0], "price": None, "coupons": []}
        url, store, _ = (None, None, None) if no_resolve else resolve(p["links"], o["title"])
        lines = [f"🔔 <b>Alerta: {html.escape(hit['name'])}</b>", "",
                 f"<b>{html.escape(o['title'])}</b>"]
        if o.get("price"):
            lines.append(f"💰 R$ {fmt_money(o['price'])}" + (f" (era R$ {fmt_money(o['old'])})" if o.get("old") else ""))
        if o.get("coupons"):
            lines.append("🎟️ Cupom: " + " ou ".join(f"<code>{html.escape(c)}</code>" for c in o["coupons"]))
        if store:
            lines.append(f"🏪 {html.escape(store)}")
        lines += ["", f"👉 {html.escape(url or (p['links'][0] if p['links'] else 'sem link'))}",
                  f"(visto em {p['time']:%H:%M})"]
        msg = "\n".join(lines)
        if dry or not chat_id:
            print("[alerta simulado]\n" + msg)
        else:
            r = send(token, msg, url or "", chat=chat_id)
            print("alerta enviado" if r.get("ok") else f"[erro alerta] {r}", "|", o["title"])
            seen.append(p["id"])          # simulação não marca como visto
    json.dump(seen[-500:], open(ALERTS_FILE, "w"))


def product_image(url):
    """Foto oficial do produto (og:image da página da loja). None se não achar."""
    try:
        _, page = fetch(url, timeout=15)
    except Exception:
        return None
    m = (re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)', page)
         or re.search(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image', page))
    img = html.unescape(m.group(1)) if m else None
    return img if img and img.startswith("http") else None


def send_offer(token, text, url, img=None):
    """Com foto: sendPhoto (legenda até 1024). Sem foto ou se a foto falhar: mensagem com prévia do link."""
    img = img or product_image(url)
    if img and len(text) <= 1024:
        data = urllib.parse.urlencode({"chat_id": "@" + CFG["our_channel"], "photo": img,
                                       "caption": text, "parse_mode": "HTML"}).encode()
        try:
            req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendPhoto", data=data)
            with urllib.request.urlopen(req, timeout=30) as r:
                res = json.load(r)
            if res.get("ok"):
                return res
        except Exception:
            pass
    return send(token, text, url)


def send(token, text, url, chat=None):
    data = urllib.parse.urlencode({
        "chat_id": chat or "@" + CFG["our_channel"], "text": text, "parse_mode": "HTML",
        "link_preview_options": json.dumps({"url": url, "prefer_large_media": True}),
    }).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=data)
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-resolve", action="store_true")
    ap.add_argument("--fixtures")
    ap.add_argument("--ignore-hours", action="store_true")
    ap.add_argument("--lookback", type=int, help="minutos para trás (teste)")
    ap.add_argument("--all", action="store_true", help="simulação: monta o post de todas as candidatas")
    a = ap.parse_args()

    now = dt.datetime.now(BRT)
    h0, h1 = CFG["post_hours"]
    if not a.ignore_hours and not (h0 <= now.hour < h1):
        print(f"Fora do horário ({now:%H:%M}); nada a fazer.")
        return

    sources = [s.strip().lstrip("@") for s in os.environ.get("SOURCES", "").split(",") if s.strip()]
    alias = {src: f"fonte {i + 1}" for i, src in enumerate(sources)}   # o log é público: sem nomes
    if not sources:
        sys.exit("SOURCES vazio.")
    posted_last_hour, posted_words = our_state(a.fixtures)

    cands = {}
    since = now - dt.timedelta(minutes=a.lookback or CFG["lookback_minutes"])
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    for src in sources:
        try:
            posts = parse_channel(channel_html(src, a.fixtures), src)
        except Exception as ex:
            print(f"[aviso] não li {alias[src]}: {type(ex).__name__}")
            continue
        check_alerts([p for p in posts if p["time"] >= since], token,
                     os.environ.get("ALERT_CHAT_ID"), a.dry_run, a.no_resolve)
        for p in posts:
            if p["time"] < since or re.search(CFG["block"], p["text"], re.I):
                continue
            o = extract(p)
            if not o or not o["tag"] or o["tag"] in CFG.get("skip_tags", []) or any(similar(o["words"], w) for w in posted_words):
                continue
            o.update(links=p["links"], seen=[src], time=p["time"])
            twin = next((c for c in cands.values() if similar(c["words"], o["words"])), None)
            if twin:                            # mesma oferta em outro canal ou repetida
                if src not in twin["seen"]:
                    twin["seen"].append(src)
                twin["links"] += o["links"]
            else:
                cands[o["key"]] = o

    for o in cands.values():
        o["super"] = is_super(o)
    supers = [o for o in cands.values() if o["super"]]
    normal = sorted((o for o in cands.values() if not o["super"]), key=score, reverse=True)
    slots = max(0, CFG["max_per_hour"] - posted_last_hour)
    chosen = supers + normal[:min(slots, 1)]   # no máx. 1 normal por rodada, para espalhar
    if a.all and a.dry_run:
        chosen = supers + normal

    print(f"{now:%d/%m %H:%M} | candidatas: {len(cands)} | postadas na última hora: "
          f"{posted_last_hour} | super ofertas: {len(supers)} | vai postar: {len(chosen)}")
    if a.dry_run:
        for o in supers + normal:
            print(f"  {'SUPER ' if o['super'] else ''}{score(o):5.1f} #{o['tag']:<13} "
                  f"R$ {fmt_money(o['price']) if o['price'] else '?':>8} [{', '.join(alias.get(x, x) for x in o['seen'])}] {o['title'][:60]}")
    for o in chosen:
        if a.no_resolve:
            o["url"], o["store"], o["img"] = "(link da loja resolvido no GitHub)", None, None
        else:
            o["url"], o["store"], o["img"] = resolve(o["links"], o["title"], allow_generic=(o["tag"] == "cupom"))
            if not o["url"]:
                print(f"[pulei] sem link de loja: {o['title']}")
                continue
            o["url"] = affiliate(o["url"])
        msg = compose(o)
        if a.dry_run:
            foto = (o.get("img") or product_image(o["url"]) or "SEM FOTO") if not a.no_resolve else "-"
            print("-" * 40 + f"\n[{' / '.join(alias.get(x, x) for x in o['seen'])}] foto: {foto[:90]}\n{msg}")
        else:
            r = send_offer(token, msg, o["url"], o.get("img"))
            print("postado" if r.get("ok") else f"[erro] {r}", "|", o["title"])


if __name__ == "__main__":
    main()
