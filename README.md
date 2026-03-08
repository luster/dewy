# Dewy – Aqara Dew Point Dashboard

A lightweight local dashboard that reads temperature and humidity from your Aqara sensors via the official Aqara Cloud API and calculates the **dew point** for each sensor in real time.

## Why dew point?

The Aqara app shows temperature and humidity but offers no derived units. Dew point tells you the temperature at which moisture will start condensing on surfaces — useful for spotting mould risk, comfort levels, and ventilation needs.

The margin between air temperature and dew point is shown as a bar:
| Margin | Meaning |
|--------|---------|
| < 2 °C | Condensation risk (red) |
| 2–5 °C | Watch humidity (yellow) |
| > 5 °C | Comfortable (green) |

Dew point is calculated using the **Magnus-Tetens formula**:

```
γ = ln(RH/100) + (17.625 × T) / (243.04 + T)
Td = 243.04 × γ / (17.625 − γ)
```

---

## Quick start

### 1. Get Aqara developer credentials

1. Sign up at [developer.aqara.com](https://developer.aqara.com)
2. Create a new application
3. Note your **App ID**, **App Key**, and **Key ID**

### 2. Configure

```bash
cp .env.example .env
# Edit .env and fill in your credentials + region
```

### 3. Install & run

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

### 4. Authorise

Open <http://localhost:5000/setup> in your browser and click **Authorise with Aqara**.
You'll be redirected to the Aqara login page. After approving access you'll land back on the dashboard automatically.

Tokens are stored locally in `tokens.json` and refreshed automatically.

---

## Configuration reference (`.env`)

| Variable | Required | Description |
|----------|----------|-------------|
| `AQARA_APP_ID` | ✓ | App ID from developer console |
| `AQARA_APP_KEY` | ✓ | App Key (used for signing, never sent to client) |
| `AQARA_KEY_ID` | ✓ | Key ID from developer console |
| `AQARA_REGION` | ✓ | `us` / `eu` / `cn` / `sg` / `kr` / `ru` |
| `HOST` | | Bind address (default `127.0.0.1`) |
| `PORT` | | Port (default `5000`) |
| `FLASK_DEBUG` | | `true` for debug mode |

## Expose on your local network

Set `HOST=0.0.0.0` in `.env` to make the dashboard reachable from other devices on your network.
The Aqara OAuth redirect URI must be reachable too — update your developer app's redirect URI accordingly if you change the host/port.

## Supported sensors

Any Aqara temperature & humidity sensor paired with an M2/M3/E1 hub, including:
- WSDCGQ01LM, WSDCGQ11LM, WSDCGQ12LM (T&H series)
- WSDCGQ01LM (basic)
- Any future model that reports resource IDs `0.1.85` (temperature) and `0.2.85` (humidity)

The dashboard auto-discovers sensors — no configuration needed beyond credentials.
