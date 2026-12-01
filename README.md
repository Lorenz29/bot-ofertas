# bot-ofertas

Bot de Telegram que avisa cuando un producto vuelve a stock. Corre como servicio en un servidor propio (por ejemplo, un LXC de Proxmox).

## Cómo funciona

[bot.py](bot.py) queda corriendo todo el tiempo:

- **Escucha tus comandos** por Telegram y responde en segundos.
- **Revisa cada producto con su propio intervalo** (15 minutos por defecto), leyendo su JSON-LD (schema.org `Product`/`Offer`), que traen la mayoría de las tiendas: Tiendanube, VTEX, Shopify, WooCommerce, Bidcom, etc.
- **Te avisa solo cuando un producto pasa de sin stock a en stock** (y está por debajo del precio máximo, si le pusiste uno).

Solo obedece al chat de `TELEGRAM_CHAT_ID`. No usa dependencias externas: alcanza con Python 3.

> ¿Por qué no GitHub Actions? Algunas tiendas (Bidcom, por ejemplo) bloquean las IPs de datacenter con un 403, y además el cron de GitHub se atrasaba horas.

## Comandos

| Comando | Qué hace |
|---|---|
| `/add <url> [-p precio_max] [-t intervalo]` | Empieza a vigilar un producto |
| `/list` | Lista los productos vigilados |
| `/del <n>` | Deja de vigilar el producto `n` de `/list` |
| `/check` | Revisa todo ahora |

Ejemplo: `/add https://tienda.com/producto -p 50000 -t 60` vigila ese producto cada 60 segundos y avisa solo si vuelve a stock a $50.000 o menos.

- `-p`: precio máximo. Es opcional; sin él, avisa a cualquier precio.
- `-t`: cada cuánto revisarlo, en segundos (`60`) o con unidad (`90s`, `5m`, `1h`). Sin `-t` usa 900 s (15 min), que se cambia con `CHECK_EVERY`. El mínimo es 30 s, para que la tienda no te bloquee.

## Instalación (Debian/Ubuntu, por ejemplo un LXC)

Como root:

```bash
apt update && apt install -y curl
curl -fsSL https://raw.githubusercontent.com/Lorenz29/bot-ofertas/main/deploy/install.sh | bash
```

La primera vez te pide el token del bot y tu chat id, y los guarda en `/etc/stock-bot.env`. Instala el código en `/opt/bot-ofertas` y deja el servicio `stock-bot` andando, con arranque automático.

- **Actualizar:** volvé a correr el mismo comando (hace `git pull` y reinicia).
- **Ver logs:** `journalctl -u stock-bot -f`
- **Reiniciar:** `systemctl restart stock-bot`
- **Cambiar token, chat id o intervalo:** editá `/etc/stock-bot.env` y reiniciá.
- **Estado (productos):** `/var/lib/stock-bot/state.json`

### Conseguir token y chat id

1. **Token:** en Telegram hablale a [@BotFather](https://t.me/BotFather), mandá `/newbot` y copiá el token.
2. **Chat id:** mandale cualquier mensaje a tu bot y abrí `https://api.telegram.org/bot<TOKEN>/getUpdates`. Es el número de `"chat":{"id": ...}`. Esto hacelo antes de prender el servicio, porque una vez que corre consume los mensajes. Si te equivocaste, el log muestra `ignoro mensaje de otro chat: <id>` con el id correcto.

## Correrlo a mano

```bash
TELEGRAM_TOKEN=... TELEGRAM_CHAT_ID=... python3 bot.py
```
