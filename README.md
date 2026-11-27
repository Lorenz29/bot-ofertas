# bot-ofertas

Bot de Telegram que avisa cuando un producto vuelve a stock. Corre gratis en GitHub Actions cada 30 minutos.

## Cómo funciona

En cada corrida, [bot.py](bot.py):

1. Lee los comandos que le mandaste al bot por Telegram.
2. Abre cada producto y lee su JSON-LD (schema.org `Product`/`Offer`), que traen la mayoría de las tiendas: Tiendanube, VTEX, Shopify, WooCommerce, Bidcom, etc.
3. Te manda un mensaje solo cuando un producto **pasa de sin stock a en stock** (y está por debajo del precio máximo, si le pusiste uno).

El estado (tu lista de productos) se guarda **cifrado** en `state.json.enc`: el workflow lo descifra al empezar, y al terminar lo vuelve a cifrar y lo commitea. Así el repo puede ser público sin que nadie vea qué vigilás. Los logs tampoco muestran nombres ni URLs.

## Configuración

1. **Creá el bot:** en Telegram hablale a [@BotFather](https://t.me/BotFather), mandá `/newbot` y copiá el token.
2. **Conseguí tu chat id:** mandale cualquier mensaje a tu bot y abrí
   `https://api.telegram.org/bot<TOKEN>/getUpdates`. El número que aparece en `"chat":{"id": ...}` es tu chat id.
3. **Cargá los secrets en GitHub:** Settings → Secrets and variables → Actions → New repository secret:
   - `TELEGRAM_TOKEN`
   - `TELEGRAM_CHAT_ID`
   - `STATE_KEY`: una clave larga cualquiera para cifrar el estado (por ejemplo, la salida de `openssl rand -base64 32`). **Si la perdés o la cambiás, se pierde la lista** y hay que volver a cargar los productos.
4. **Dale permiso de escritura al workflow:** Settings → Actions → General → Workflow permissions → *Read and write permissions*.
5. **Probalo:** Actions → stock-bot → *Run workflow*.

## Comandos

| Comando | Qué hace |
|---|---|
| `/add <url> [precio_max]` | Empieza a vigilar un producto |
| `/list` | Lista los productos vigilados |
| `/del <n>` | Deja de vigilar el producto `n` de `/list` |
| `/check` | Fuerza un chequeo en la próxima corrida |

Los comandos no se responden al instante: los toma la siguiente corrida (hasta ~30 min). Para que sea inmediato, corré el workflow a mano desde Actions.

El bot solo obedece al chat de `TELEGRAM_CHAT_ID`.

## Notas

- **Repo público:** los minutos de Actions son ilimitados. Lo único visible es que el bot existe y cuántos productos vigila (en los logs se ve "producto 1, producto 2…").
- **Inactividad:** GitHub pausa los workflows programados de repos públicos después de 60 días sin actividad. Los commits del estado cuentan como actividad, pero si no cambia nada en dos meses, puede pausarse: lo reactivás desde Actions.
- **Tiendas sin JSON-LD:** si la página no lo trae (algunas tiendas cargan todo con JavaScript), `/add` responde con un error.
- **El cron de GitHub se puede atrasar** algunos minutos en horas pico.
- Si una tienda falla 6 veces seguidas (~3 h), el bot te avisa.

## Correrlo local

```bash
TELEGRAM_TOKEN=... TELEGRAM_CHAT_ID=... python3 bot.py
```

No usa dependencias externas, solo la librería estándar de Python.
