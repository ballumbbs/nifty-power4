# Nifty + MCX (Silver Mini, Gold, Crude Oil) + Crypto (BTC, ETH): EMA 200 + trend-line alerts (GitHub Actions + Telegram)

Since 18 Dec 2026 every bot uses **one setup only** (Power-4 and Fast-3 were removed):

**15-minute candles + EMA 200 + a trend line drawn through at least 2 swing points**
- 🟢 **BUY CALL** — the candle closes **above EMA 200** and closes above a **falling** trend line
  (2+ lower swing highs: the pullback in an uptrend breaks out).
- 🔴 **BUY PUT** — the candle closes **below EMA 200** and closes below a **rising** trend line
  (2+ higher swing lows: the bounce in a downtrend breaks down).

A swing high/low is the highest high / lowest low of 7 candles (3 each side). A line counts only if no candle
broke it between its points and no candle closed through it before the breakout. Each line gives one alert.
Alerts only — the message suggests a stop (the pullback low / bounce high) but the bot doesn't track exits.
The logic is in `ema200tl.py`.

| Bot | Data | Alert hours | Page |
|---|---|---|---|
| Nifty (`power4.py`) | Yahoo `^NSEI`, 59 days of 15-min candles | 9:30 AM – 3:00 PM | `/` |
| Silver Mini (`silver_power4.py`) | COMEX `SI=F` × `USDINR=X` → ≈ ₹/kg, MCX hours only (9 AM – 11:30 PM) | 9:15 AM – 11:00 PM | `/silver/` |
| Gold (same file) | COMEX `GC=F` × `USDINR=X` → ≈ ₹/10 g | 9:15 AM – 11:00 PM | `/gold/` |
| Crude Oil (same file) | NYMEX `CL=F` × `USDINR=X` → ≈ ₹/barrel | 9:15 AM – 11:00 PM | `/crude/` |
| Bitcoin, Ethereum (`crypto_bot.py`) | CoinDCX public candles `B-BTC_USDT`, `B-ETH_USDT` (Yahoo backup) | 24/7 | `/btc/`, `/eth/` |

Data can differ a little from the Groww chart (Nifty index vs futures; silver is estimated). Check the chart before
entering. Not financial advice — paper-trade first.

## Setup (about 15 minutes)

### 1. Create a Telegram bot
1. In Telegram, open **@BotFather**, send `/newbot`, and follow the steps.
2. Copy the **token** it gives you (looks like `123456:ABC-...`). Keep it secret.
3. Open your new bot and send it any message, e.g. `hi`.
4. In a browser, open `https://api.telegram.org/bot<YOUR_TOKEN>/getUpdates`
   and find `"chat":{"id":123456789` — that number is your **chat ID**.

### 2. Put this code on GitHub
1. Create a new **public** repository (public repos get unlimited free Actions minutes).
2. Upload all files from this folder, keeping the folders (`.github/workflows/power4.yml`, `docs/`, `power4.py`).

### 3. Add your secrets
Repository → **Settings → Secrets and variables → Actions → New repository secret**:
- `TELEGRAM_TOKEN` = your bot token
- `TELEGRAM_CHAT_ID` = your chat ID

Optional, under the **Variables** tab: `P4_EXPIRY_WEEKDAY` = `1` for Tuesday (default), `0` for Monday, etc.

### 4. Allow the bot to save its status
Settings → **Actions → General → Workflow permissions** → choose **Read and write permissions** → Save.

### 5. Turn on the website
Settings → **Pages** → Source: **Deploy from a branch** → Branch: `main`, folder `/docs` → Save.
Your site will be at `https://<your-username>.github.io/<repo-name>/`.

### 6. Test it
**Actions** tab → **Power-4 alerts** → **Run workflow** → mode `test`.
You should get "✅ Power-4 bot is connected" on Telegram within a minute.
Run it again with mode `run` to fill the website with the latest data.

## Crypto notes

`crypto_bot.py` reads CoinDCX's public 15-min candles (no API key, last 1,000 candles ≈ 10 days) and runs 24/7 in its
own workflow (`.github/workflows/crypto.yml`, loop in `crypto_loop.py`). Alerts say BUY/LONG or SELL/SHORT; on
CoinDCX Go (spot) a SELL means exit what you hold — shorting needs futures. To add a coin, add a line to `COINS`.

## Good to know
- GitHub's scheduled runs can start a few minutes late (sometimes 10–15+) when GitHub is busy,
  so alerts can arrive late. Check the chart before entering.
- It doesn't know NSE holidays or shifted expiry days; it simply finds no new candles on holidays.
- GitHub pauses scheduled workflows in repos with no activity for 60 days; the bot's own status
  commits normally keep it active, but re-enable it from the Actions tab if it ever stops.

## MCX notes (Silver Mini, Gold, Crude Oil)

Yahoo has no MCX prices, so each rupee price is estimated: world futures price × USD/INR × unit conversion ×
a calibration factor (set in `COMMODITIES` in `silver_power4.py`). If a bot's "≈" price drifts away from Groww,
set its repo variable to: current factor × Groww futures price ÷ the bot's price —
`SP4_MCX_FACTOR` (silver), `MCX_FACTOR_GOLD`, `MCX_FACTOR_CRUDE`.
All three run in one workflow (`.github/workflows/silver-power4.yml`, loop in `silver_loop.py`); pages in `docs/<name>/`.

## Crypto notes

`crypto_bot.py` reads CoinDCX's public 15-min candles (no API key, last 1,000 candles ≈ 10 days) and runs 24/7 in its
own workflow (`.github/workflows/crypto.yml`, loop in `crypto_loop.py`). Alerts say BUY/LONG or SELL/SHORT; on
CoinDCX Go (spot) a SELL means exit what you hold — shorting needs futures. To add a coin, add a line to `COINS`.

## Good to know
- GitHub's scheduled runs can start a few minutes late (sometimes 10–15+) when GitHub is busy,
  so alerts can arrive late. Check the chart before entering.
- It doesn't know NSE holidays or shifted expiry days; it simply finds no new candles on holidays.
- GitHub pauses scheduled workflows in repos with no activity for 60 days; the bot's own status
  commits normally keep it active, but re-enable it from the Actions tab if it ever stops.

## Silver Mini notes

Yahoo has no MCX prices, so the bot builds a rupee silver price from COMEX silver × USD/INR × 32.15 oz/kg × a
calibration factor (1.186, set 3 Dec 2026). If the "Silver Mini ≈" price drifts from Groww, set the repo variable
`SP4_MCX_FACTOR` to: current factor × Groww Silver Mini price ÷ the bot's price. Files: `silver_power4.py`,
`silver_loop.py`, `.github/workflows/silver-power4.yml`, `docs/silver/`.

## Crypto notes

`crypto_bot.py` reads CoinDCX's public 15-min candles (no API key, last 1,000 candles ≈ 10 days) and runs 24/7 in its
own workflow (`.github/workflows/crypto.yml`, loop in `crypto_loop.py`). Alerts say BUY/LONG or SELL/SHORT; on
CoinDCX Go (spot) a SELL means exit what you hold — shorting needs futures. To add a coin, add a line to `COINS`.

## Good to know
- Actions → run a workflow with mode `test` (Telegram check) or `demo` (replays the last 5 signals).
- GitHub can start runs late when busy, so alerts can arrive a few minutes late.
- The bots don't know NSE/MCX holidays; they just find no new candles.
