# Nifty Power-4 alerts (GitHub Actions + Telegram)

Checks Nifty 50 every 5 minutes during market hours on GitHub's servers — your computer can be off.
When all four Power-4 conditions line up on a closed 15-minute candle, it sends a Telegram message
to your phone (for example: "🟢 POWER-4: BUY NIFTY 25,850 CE (ATM) · Stop 25,814 · Target 25,958"),
and updates a status website on GitHub Pages.

**Rules:** close > EMA 20 > EMA 50 · RSI 14 between 55 and 70 and rising · NIFTYBEES above its VWAP ·
close above the 9:15 candle's high (puts: the mirror image). Entries 9:30 AM – 2:30 PM (1 PM on expiry day).
Stop 1 × ATR(14), target 2 × ATR, exit at 3:15 PM. One losing trade ends the day.

Data comes from Yahoo Finance (Nifty 50 `^NSEI`, and `NIFTYBEES.NS` for VWAP because the index has no volume).
It can differ slightly from the Groww futures chart. Not financial advice — paper-trade first.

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

## Good to know
- GitHub's scheduled runs can start a few minutes late (sometimes 10–15+) when GitHub is busy,
  so alerts can arrive late. Check the chart before entering.
- It doesn't know NSE holidays or shifted expiry days; it simply finds no new candles on holidays.
- GitHub pauses scheduled workflows in repos with no activity for 60 days; the bot's own status
  commits normally keep it active, but re-enable it from the Actions tab if it ever stops.

---

# MCX Silver Mini Power-4 (second bot in this repo)

Same Power-4 rules, applied to silver during MCX hours. Uses the **same Telegram bot and secrets** — nothing new to set up.

**Rules (15-min):** close > EMA 20 > EMA 50 · RSI 14 between 55 and 70 and rising · price above today's VWAP ·
close above the 9:00 AM candle's high (puts: mirror image). Entries 9:15 AM – 10:30 PM, stop 1 × ATR(14),
target 2 × ATR, exit by 11:15 PM. One losing trade ends the day.

**Data:** Yahoo has no MCX prices, so the bot builds a rupee silver price from COMEX silver futures (`SI=F`, with its own
volume for VWAP) × USD/INR (`USDINR=X`) × 32.15 oz/kg. MCX Silver Mini moves with this closely, but the rupee level is
a little different (import duty, contract month). That's why alerts give stop and target as **₹ per kg from your entry
price on Groww**, and tell you to buy the ATM strike nearest to the Silver Mini futures price.

The bot multiplies by a calibration factor (1.186, set on 3 Dec 2026 from the Silver Mini Feb future) so its ₹ numbers
match Groww. If they drift apart, set the repo variable `SP4_MCX_FACTOR` (Settings → Secrets and variables → Actions →
Variables) to: current factor × Groww Silver Mini price ÷ the bot's "Silver Mini ≈" price.

- Files: `silver_power4.py`, `silver_loop.py`, `.github/workflows/silver-power4.yml`, `docs/silver/`
- Website: `https://<your-username>.github.io/<repo-name>/silver/`
- Test: Actions → **Silver Mini Power-4 alerts** → Run workflow → `test` (or `demo` to replay the last day)
- Doesn't know MCX holidays; on those days it simply sends nothing useful — check the chart before entering.

---

# FAST-3 (5-minute, runs alongside Power-4)

A faster setup for catching the move early. It runs inside the same 5-minute check as Power-4 and uses the
**same Telegram bot** — nothing new to set up. Messages start with ⚡ FAST-3.

**Rules (closed 5-min candle):**
1. **Trigger:** Nifty closes through a key level it was on the other side of one candle earlier — opening-range
   high/low (9:15–9:30), previous day high/low, or a round 100 — or NIFTYBEES crosses its VWAP.
2. **Volume:** NIFTYBEES volume ≥ 2× its average at the same time of day over the last 5 sessions.
3. **VWAP:** NIFTYBEES on the trade's side of VWAP.
- **Filter:** Nifty close on the trade's side of EMA 9, and the candle closes in that direction.

Entries 9:30–11:30 AM and 1:30–2:30 PM (lunch skipped; none after 1 PM on expiry day). Stop 1.5 × ATR, target
3 × ATR (1:2), exit 3:15 PM. Max 3 trades a day; 2 losses end the day.

**Comparison:** every closed Fast-3 and Power-4 trade is logged (in `docs/status.json` → `fast3`). Every Friday after
3:20 PM the bot sends a scorecard. To test on past data any time: **Actions → Power-4 alerts → Run workflow →
`fast3-backtest`** (last 59 days — the most Yahoo keeps for 5-min data — result in Telegram and in the run log).

Optional variable: `F3_VOL_X` (default `2.0`) — the volume multiple needed.
