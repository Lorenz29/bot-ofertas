#!/usr/bin/env python3
"""Bot de Telegram que avisa cuando un producto vuelve a stock.

Queda corriendo como servicio (ver deploy/). Todo el tiempo:
  1. Escucha los comandos que le mandás al bot (long polling, responde al toque):
       /add <url> [-p precio_max] [-t intervalo]   agrega un producto
       /list                     lista los productos vigilados
       /del <n>                  borra el producto n de /list
       /check                    chequea todo ahora
  2. Revisa cada producto con su propio intervalo (-t; CHECK_EVERY = 15 min por defecto) leyendo su
     JSON-LD (schema.org Product/Offer), que usan Bidcom, Tiendanube, VTEX, Shopify,
     WooCommerce y muchas tiendas más.
  3. Avisa solo en la transición "sin stock -> en stock" (y si cumple el precio máx).

El estado queda en STATE_FILE. Solo obedece comandos del chat TELEGRAM_CHAT_ID.
"""
import json
import os
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

TOKEN = os.environ["TELEGRAM_TOKEN"]
CHAT_ID = str(os.environ["TELEGRAM_CHAT_ID"])
STATE_FILE = Path(os.getenv("STATE_FILE", "state.json"))
CHECK_EVERY = int(os.getenv("CHECK_EVERY", "900"))  # intervalo por defecto entre chequeos (s)
MIN_EVERY = 30                                      # intervalo mínimo permitido con -t
POLL_TIMEOUT = 50                                   # long polling de Telegram
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"


# ---------- Telegram ----------
def tg(method: str, **params):
    data = urllib.parse.urlencode(params).encode()
    timeout = int(params.get("timeout", 0)) + 30
    with urllib.request.urlopen(f"https://api.telegram.org/bot{TOKEN}/{method}", data, timeout=timeout) as r:
        return json.load(r)["result"]


def send(text: str) -> None:
    tg("sendMessage", chat_id=CHAT_ID, text=text, disable_web_page_preview="true")


# ---------- Estado ----------
def load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text())
    return {"offset": 0, "products": []}


def save_state(state: dict) -> None:
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n")
    tmp.replace(STATE_FILE)  # atómico: nunca queda un state.json a medio escribir


# ---------- Scraping ----------
def fetch(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "es-AR,es"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def _find_product(node):
    if isinstance(node, list):
        for n in node:
            if (p := _find_product(n)):
                return p
    elif isinstance(node, dict):
        t = node.get("@type")
        if t == "Product" or (isinstance(t, list) and "Product" in t):
            return node
        for key in ("@graph", "mainEntity"):
            if key in node and (p := _find_product(node[key])):
                return p
    return None


def parse_offer(html: str) -> dict:
    """Devuelve {name, in_stock, price} a partir del JSON-LD de la página."""
    for block in re.findall(r"<script[^>]+application/ld\+json[^>]*>(.*?)</script>", html, re.S | re.I):
        try:
            product = _find_product(json.loads(block.strip()))
        except json.JSONDecodeError:
            continue
        if not product:
            continue
        offers = product.get("offers") or {}
        offers = offers if isinstance(offers, list) else [offers]
        # AggregateOffer puede traer sub-offers
        flat = []
        for o in offers:
            if isinstance(o.get("offers"), list):
                flat.extend(o["offers"])
            flat.append(o)
        in_stock = any(str(o.get("availability", "")).rstrip("/").endswith(("InStock", "LimitedAvailability", "OnlineOnly"))
                       for o in flat)
        prices = []
        for o in flat:
            raw = o.get("price") or o.get("lowPrice")
            try:
                prices.append(float(str(raw).replace(",", ".")))
            except (TypeError, ValueError):
                pass
        return {"name": product.get("name", "?"), "in_stock": in_stock, "price": min(prices) if prices else None}
    raise ValueError("la página no tiene JSON-LD de producto")


def fmt_price(p) -> str:
    return "?" if p is None else f"${p:,.0f}".replace(",", ".")


# ---------- Comandos ----------
HELP = (
    "Comandos:\n"
    "/add <url> [-p precio_max] [-t intervalo]\n"
    "   ej: /add https://tienda.com/algo -p 50000 -t 60\n"
    "   -t en segundos, o con unidad: 90s, 5m, 1h\n"
    "/list\n/del <n>\n/check\n\n"
    f"Por defecto reviso cada {CHECK_EVERY // 60} min (mínimo {MIN_EVERY}s) y te aviso "
    "cuando un producto pase de sin stock a en stock."
)


def parse_price(text: str) -> float:
    return float(text.replace("$", "").replace(".", "").replace(",", "."))


def parse_duration(text: str) -> int:
    """'60' / '60s' -> 60, '5m' -> 300, '1h' -> 3600."""
    m = re.fullmatch(r"(\d+)\s*([smh]?)", text.strip().lower())
    if not m:
        raise ValueError
    return int(m[1]) * {"": 1, "s": 1, "m": 60, "h": 3600}[m[2]]


def fmt_every(sec: int) -> str:
    if sec % 3600 == 0:
        return f"{sec // 3600} h"
    if sec % 60 == 0:
        return f"{sec // 60} min"
    return f"{sec} s"


def parse_add(args: list) -> tuple:
    """/add <url> [-p precio] [-t intervalo]. También acepta /add <url> <precio> (formato viejo)."""
    url, rest = args[0], args[1:]
    max_price, every = None, CHECK_EVERY
    i = 0
    while i < len(rest):
        flag = rest[i]
        if flag in ("-p", "-t"):
            if i + 1 >= len(rest):
                raise ValueError(f"falta el valor después de {flag}")
            val = rest[i + 1]
            i += 2
        elif i == 0 and not flag.startswith("-"):
            flag, val = "-p", flag  # formato viejo: /add <url> <precio>
            i += 1
        else:
            raise ValueError(f"no entiendo «{flag}»")
        if flag == "-p":
            try:
                max_price = parse_price(val)
            except ValueError:
                raise ValueError(f"el precio «{val}» no es un número") from None
        else:
            try:
                every = parse_duration(val)
            except ValueError:
                raise ValueError(f"el intervalo «{val}» no es válido (ej: 60, 90s, 5m, 1h)") from None
            if every < MIN_EVERY:
                raise ValueError(f"el intervalo mínimo es {MIN_EVERY}s, para no hacer que la tienda te bloquee")
    return url, max_price, every


def handle_commands(state: dict, wait: int) -> bool:
    """Espera mensajes nuevos (hasta `wait` s). Devuelve True si pidieron /check."""
    check_now = False
    updates = tg("getUpdates", offset=state["offset"], timeout=wait)
    for u in updates:
        state["offset"] = u["update_id"] + 1
        msg = u.get("message") or {}
        if str(msg.get("chat", {}).get("id")) != CHAT_ID:
            print(f"ignoro mensaje de otro chat: {msg.get('chat', {}).get('id')}", flush=True)
            continue  # no obedece a nadie más
        parts = (msg.get("text") or "").split()
        if not parts:
            continue
        cmd, args = parts[0].split("@")[0].lower(), parts[1:]

        if cmd == "/add" and args:
            try:
                url, max_price, every = parse_add(args)
            except ValueError as e:
                send(f"❌ {e}\nUso: /add <url> [-p precio_max] [-t intervalo]")
                continue
            if any(p["url"] == url for p in state["products"]):
                send("Ya lo estaba vigilando. Si querés cambiarle algo, borralo con /del y agregalo de nuevo.")
                continue
            try:
                info = parse_offer(fetch(url))
            except Exception as e:
                send(f"❌ No pude leer ese producto: {e}")
                continue
            price_ok = max_price is None or (info["price"] is not None and info["price"] <= max_price)
            state["products"].append({"url": url, "name": info["name"], "max_price": max_price,
                                      "every": every, "last_check": time.time(),
                                      "in_stock": info["in_stock"], "price": info["price"],
                                      "price_ok": price_ok})
            estado = "✅ en stock" if info["in_stock"] else "⛔ sin stock"
            send(f"Agregado: {info['name']}\n{estado} · {fmt_price(info['price'])}"
                 + (f" · tope {fmt_price(max_price)}" if max_price else "")
                 + f"\nLo reviso cada {fmt_every(every)}")
        elif cmd == "/list":
            if not state["products"]:
                send("No estoy vigilando nada. Usá /add <url>")
                continue
            lines = [f"{i}. {'✅' if p['in_stock'] else '⛔'} {p['name'][:60]} · {fmt_price(p['price'])}"
                     + (f" (tope {fmt_price(p['max_price'])})" if p.get("max_price") else "")
                     + f" · cada {fmt_every(every_of(p))}"
                     for i, p in enumerate(state["products"], 1)]
            send("\n".join(lines))
        elif cmd == "/del" and args and args[0].isdigit():
            i = int(args[0]) - 1
            if 0 <= i < len(state["products"]):
                send(f"Borrado: {state['products'].pop(i)['name']}")
            else:
                send("Número inválido, mirá /list")
        elif cmd == "/check":
            check_now = True
        else:
            send(HELP)
    return check_now


# ---------- Chequeo ----------
def every_of(p: dict) -> int:
    return p.get("every") or CHECK_EVERY


def next_due(p: dict) -> float:
    return p.get("last_check", 0) + every_of(p)


def check_product(i: int, p: dict) -> None:
    p["last_check"] = time.time()
    try:
        info = parse_offer(fetch(p["url"]))
    except Exception as e:
        p["errors"] = p.get("errors", 0) + 1
        print(f"[{i}] ERROR {p['url']}: {e}", flush=True)
        if p["errors"] == max(1, 3 * 3600 // every_of(p)):  # ~3 h seguidas fallando
            send(f"⚠️ Hace rato que no puedo leer:\n{p['name']}\n{p['url']}\n({e})")
        return
    p["errors"] = 0
    price_ok = p.get("max_price") is None or (info["price"] is not None and info["price"] <= p["max_price"])
    was_available = p["in_stock"] and p.get("price_ok", True)
    now_available = info["in_stock"] and price_ok
    if now_available and not was_available:
        send(f"🟢 ¡Volvió a stock!\n{info['name']}\nPrecio: {fmt_price(info['price'])}\n{p['url']}")
    p.update(in_stock=info["in_stock"], price=info["price"], price_ok=price_ok, name=info["name"])
    print(f"[{i}] {'IN ' if info['in_stock'] else 'OUT'} {fmt_price(info['price']):>12}  {p['name'][:60]}",
          flush=True)


def main() -> None:
    state = load_state()
    print(f"arrancando: {len(state['products'])} productos, intervalo por defecto {CHECK_EVERY}s", flush=True)
    while True:
        try:
            # 1. Revisa los productos a los que les toca.
            for i, p in enumerate(state["products"], 1):
                if time.time() >= next_due(p):
                    check_product(i, p)
                    save_state(state)
            # 2. Escucha Telegram hasta que le toque al próximo producto (máx POLL_TIMEOUT).
            soonest = min((next_due(p) for p in state["products"]), default=time.time() + POLL_TIMEOUT)
            wait = int(min(max(soonest - time.time(), 0), POLL_TIMEOUT))
            check_now = handle_commands(state, wait)
            save_state(state)
            if check_now:
                for i, p in enumerate(state["products"], 1):
                    check_product(i, p)
                save_state(state)
                on = sum(p["in_stock"] for p in state["products"])
                send(f"Chequeado: {on}/{len(state['products'])} en stock. Detalle con /list")
        except Exception as e:  # sin red, Telegram caído, etc.: espera y reintenta
            print(f"error en el loop: {e!r}", flush=True)
            time.sleep(15)


if __name__ == "__main__":
    main()
