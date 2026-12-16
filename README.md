# Wolftrack Logger

Python Flask backend for logging CAN bus data from the Waveshare CANFD HAT to log files

## Local Development (With `uv`)

This project uses `uv` for dependency management and environment isolation.

### Prerequisites
- Install `uv`: `curl -LsSf https://astral.sh/uv/install.sh | sh`

### Setup

```bash
# Clone the repository
git clone https://github.com/wmBaja/wolftrack-logger.git
cd wolftrack-logger

# Sync dependencies and create the virtual environment
uv sync

# Run the application locally
uv run src/app.py
```

### Testing
Currently testing is not enforced and coverage is low. But if you want to run tests:

```bash
# Run all tests
uv run pytest

# Run with coverage
uv run pytest --cov=src --cov-report=html
```

---

## Raspberry Pi Deployment

We have built a automated deployment system to install and update `wolftrack-logger` on a Raspberry Pi 4 equipped with a Waveshare CAN-FD HAT and a DS3231 RTC.

### 1. Initial Setup (Fresh Pi)
1. Flash your Raspberry Pi with the latest OS (Trixie or Bookworm) and connect it to your home internet.
2. From your **host computer** (Windows/Mac/Linux), open a terminal in this project directory and run:
   ```bash
   python scripts/deploy.py pi@<pi-ip-address> --setup
   ```
   *The script will securely transfer the codebase to the Pi, install all system packages, configure the CAN/RTC boot overlays, create the systemd service, and finally convert the Pi into an offline Access Point named `Wolftrack`.*

## GPS CAN Telemetry

The optional GPS service configures the NEO-F10N for 10 Hz Automotive UBX-NAV-PVT output, then sends each sample over the Linux SocketCAN virtual interface selected by `GPS_CAN_CHANNEL` (default: `vcan0`). Set `GPS_ENABLED=false` in `.env` to disable GPS forwarding; the service exits successfully and systemd does not restart it. The logger listens to both that interface and `CAN_CHANNEL` (default: `can0`), recording both sources in the same BLF. `vcan0` works across the separate GPS and logger processes without CAN hardware or a physical bus acknowledgement. Serial settings come from `GPS_SERIAL_PORT` and `GPS_BAUD_RATE` (defaults: `/dev/serial0`, `230400`).

The setup service creates `vcan0` at boot, even when physical CAN interfaces are present, and configures its MTU for CAN-FD when `CAN_FD=true`. By default, BLF channel 1 is assigned to the primary `CAN_CHANNEL` and channel 2 to `vcan0`. To transmit GPS frames on a physical bus in the future, set `GPS_CAN_CHANNEL` to that interface; frames then share that interface's BLF channel and physical transmission requires the usual connected CAN network.

`CAN_GPS_BASE_ID` defaults to `0x500`. All fields are little-endian. Coordinates are signed degrees × 10⁷; speed is km/h × 100; heading is degrees × 100; altitude is signed meters × 100; and horizontal accuracy is meters × 1000. `Valid` is 1 only when NAV-PVT reports a usable 2D/3D fix. Invalid samples are still sent with their reported values and `Valid=0`.

With `CAN_FD=true`, one 32-byte frame is sent at the base ID:

| Bytes | Field | Encoding |
| --- | --- | --- |
| 0–3 | Latitude | signed 32-bit |
| 4–7 | Longitude | signed 32-bit |
| 8–11 | Speed | unsigned 32-bit |
| 12–13 | Heading | unsigned 16-bit |
| 14–17 | Altitude (MSL) | signed 32-bit |
| 18 | Fix type | unsigned 8-bit |
| 19 | Differential solution | unsigned 8-bit |
| 20 | Satellite count | unsigned 8-bit |
| 21 | Valid | unsigned 8-bit |
| 22–25 | Horizontal accuracy | unsigned 32-bit |
| 26–31 | Reserved | zero-filled |

With `CAN_FD=false`, four 8-byte frames are sent at the base ID through base ID + 3:

| ID offset | Bytes 0–7 |
| --- | --- |
| +0 | Latitude (signed 32-bit), longitude (signed 32-bit) |
| +1 | Speed (unsigned 32-bit), heading (unsigned 16-bit), 2 reserved bytes |
| +2 | Altitude (signed 32-bit), horizontal accuracy (unsigned 32-bit) |
| +3 | Valid, fix type, differential solution, satellite count, 4 reserved bytes |

### 2. Pushing Updates (Offline)
1. Connect your host computer to the `Wolftrack` Wi-Fi network broadcasted by the Pi.
2. Make your code changes locally.
3. Run the deploy script *without* the setup flag:
   ```bash
   python scripts/deploy.py pi@10.42.0.1
   ```
   *NetworkManager usually gives the Pi the `10.42.0.1` address while it is broadcasting the `Wolftrack` access point. This uses standard tools to push only the updated code over the local network and restart the logger service instantly. No internet connection is needed.*

---

## Raspberry Pi Network Management

Once the Pi is deployed, it acts as an offline Access Point. If you need to switch it back to the internet (e.g., to install a system update via `apt`), you can use the provided utility scripts directly on the Pi over SSH:

- **Switch to Client (Internet):**
  ```bash
  sudo ./scripts/switch_to_client.sh "YourHomeSSID" "YourPassword"
  ```
  *(If you omit the SSID/Password, it will simply turn off the AP and attempt to auto-connect to any known saved networks).*

- **Switch to Access Point:**
  ```bash
  sudo ./scripts/switch_to_ap.sh
  ```

---

## Project Structure

```
wolftrack-logger/
├── src/
│   ├── api/               # Flask API endpoints
│   ├── app.py             # Application entry point
│   ├── can_interface.py   # CAN bus interface
│   ├── config.py          # Configuration
│   ├── dbc_manager.py     # DBC file management
│   ├── logging_config.py  # Logging setup
│   ├── session_manager.py # Session orchestration
│   └── utils/             # Utilities & helpers
├── scripts/               # Deployment and network management scripts
│   ├── deploy.py          # Cross-platform deployment script
│   ├── setup_pi.sh        # Initial Pi setup script
│   ├── bring_can_up.sh    # Dynamic CAN interface configuration
│   └── switch_to_*.sh     # Network toggling scripts
├── tests/                 # Unit tests
├── pyproject.toml         # Project dependencies (uv)
└── .env.example           # Environment variable templates
```
