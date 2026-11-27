#!/usr/bin/env python3
"""Bot de Telegram que avisa cuando un producto vuelve a stock.

Pensado para correr cada 30 min (GitHub Actions / cron). En cada corrida:
  1. Lee los comandos nuevos que le mandaste al bot (getUpdates):
       /add <url> [precio_max]   agrega un producto
       /list                     lista los productos vigilados
       /del <n>                  borra el producto n de /list
       /check                    fuerza el chequeo (respuesta en la próxima corrida)
  2. Revisa cada producto leyendo su JSON-LD (schema.org Product/Offer),
     que usan Bidcom, Tiendanube, VTEX, Shopify, WooCommerce y muchas tiendas más.
  3. Avisa solo en la transición "sin stock -> en stock" (y si cumple el precio máx).

El estado queda en state.json (el workflow lo commitea de vuelta al repo).
Solo obedece comandos del chat TELEGRAM_CHAT_ID.
"""
import json
import os
import re
import urllib.parse
import urllib.request
from pathlib import Path

TOKEN = os.environ["TELEGRAM_TOKEN"]
CHAT_ID = str(os.environ["TELEGRAM_CHAT_ID"])
STATE_FILE = Path(os.getenv("STATE_FILE", "state.json"))
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"


# ---------- Telegram ----------
def tg(method: str, **params):
    data = urllib.parse.urlencode(params).encode()
    with urllib.request.urlopen(f"https://api.telegram.org/bot{TOKEN}/{method}", data, timeout=30) as r:
        return json.load(r)["result"]


def send(text: str) -> None:
    tg("sendMessage", chat_id=CHAT_ID, text=text, disable_web_page_preview="true")


# ---------- Estado ----------
def load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text())
    return {"offset": 0, "products": []}


def save_state(state: dict) -> None:
    STATE_FILE.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n")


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
HELP = ("Comandos:\n/add <url> [precio_max]\n/list\n/del <n>\n/check\n\n"
        "Te aviso cuando un producto pase de sin stock a en stock (cada ~30 min).")


def handle_commands(state: dict) -> None:
    updates = tg("getUpdates", offset=state["offset"], timeout=0)
    for u in updates:
        state["offset"] = u["update_id"] + 1
        msg = u.get("message") or {}
        if str(msg.get("chat", {}).get("id")) != CHAT_ID:
            continue  # ignora a cualquier otro que le escriba al bot
        parts = (msg.get("text") or "").split()
        if not parts:
            continue
        cmd, args = parts[0].split("@")[0].lower(), parts[1:]

        if cmd == "/add" and args:
            url = args[0]
            max_price = float(args[1].replace(".", "").replace(",", ".")) if len(args) > 1 else None
            if any(p["url"] == url for p in state["products"]):
                send("Ya lo estaba vigilando.")
                continue
            try:
                info = parse_offer(fetch(url))
            except Exception as e:
                send(f"❌ No pude leer ese producto: {e}")
                continue
            price_ok = max_price is None or (info["price"] is not None and info["price"] <= max_price)
            state["products"].append({"url": url, "name": info["name"], "max_price": max_price,
                                      "in_stock": info["in_stock"], "price": info["price"],
                                      "price_ok": price_ok})
            estado = "✅ en stock" if info["in_stock"] else "⛔ sin stock"
            send(f"Agregado: {info['name']}\n{estado} · {fmt_price(info['price'])}"
                 + (f" · tope {fmt_price(max_price)}" if max_price else ""))
        elif cmd == "/list":
            if not state["products"]:
                send("No estoy vigilando nada. Usá /add <url>")
                continue
            lines = [f"{i}. {'✅' if p['in_stock'] else '⛔'} {p['name'][:60]} · {fmt_price(p['price'])}"
                     + (f" (tope {fmt_price(p['max_price'])})" if p.get("max_price") else "")
                     for i, p in enumerate(state["products"], 1)]
            send("\n".join(lines))
        elif cmd == "/del" and args and args[0].isdigit():
            i = int(args[0]) - 1
            if 0 <= i < len(state["products"]):
                send(f"Borrado: {state['products'].pop(i)['name']}")
            else:
                send("Número inválido, mirá /list")
        elif cmd == "/check":
            pass  # el chequeo corre igual a continuación
        else:
            send(HELP)


# ---------- Chequeo ----------
def check_products(state: dict) -> None:
    # Ojo: en un repo público los logs de Actions son públicos -> no imprimir nombres ni URLs.
    for i, p in enumerate(state["products"], 1):
        try:
            info = parse_offer(fetch(p["url"]))
        except Exception as e:
            p["errors"] = p.get("errors", 0) + 1
            print(f"producto {i}: error ({type(e).__name__})")
            if p["errors"] == 6:  # ~3 h seguidas fallando
                send(f"⚠️ Hace rato que no puedo leer:\n{p['name']}\n{p['url']}\n({e})")
            continue
        p["errors"] = 0
        price_ok = p.get("max_price") is None or (info["price"] is not None and info["price"] <= p["max_price"])
        was_available = p["in_stock"] and p.get("price_ok", True)
        now_available = info["in_stock"] and price_ok
        if now_available and not was_available:
            send(f"🟢 ¡Volvió a stock!\n{info['name']}\nPrecio: {fmt_price(info['price'])}\n{p['url']}")
        p.update(in_stock=info["in_stock"], price=info["price"], price_ok=price_ok, name=info["name"])
        print(f"producto {i}: {'en stock' if info['in_stock'] else 'sin stock'}")


def main() -> None:
    state = load_state()
    handle_commands(state)
    check_products(state)
    save_state(state)


if __name__ == "__main__":
    main()
