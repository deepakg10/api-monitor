# API Monitor

Watches the addresses of your APIs and websites. It records uptime and response times, and sends an email when a service goes down or comes back.

![The dashboard with one service down and response times for another](docs/screenshot.png)

*The picture shows the made-up demo data.*

## What it does

- Checks each address on its own schedule, from every 15 seconds to once a day.
- Shows uptime, average and 95th percentile response time, and HTTP errors.
- Draws history for 1 hour, 24 hours, 7 days or 30 days, with a list of outages.
- Sends one email per outage and one when it ends. A single failed check does not raise an alarm.

**Stack:** Python, FastAPI, SQLite, React, TypeScript, Vite

## Set up

You need **Python 3.11 or newer** and **Node.js 22.18 or newer**.

**1. Build the web page** (from the project folder)

```bash
cd frontend
npm ci
npm run build
cd ..
```

**2. Install the server**

macOS and Linux:

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Windows (PowerShell):

```powershell
cd backend
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

**3. Choose a password.** Open `backend/.env` and set `ADMIN_PASSWORD` to at least 12 characters. The server does not start without it.

```bash
uvicorn app.main:create_app --factory --port 8000 --no-proxy-headers
```

Open http://localhost:8000.

To see charts right away, run `python -m app.demo` in `backend` once. It adds three paused monitors with made-up history.

### With Docker instead

Create `backend/.env` from `backend/.env.example` and set `ADMIN_PASSWORD` first.

```bash
docker compose up --build
```

### While changing the code

Run the server with `--reload` in one terminal and `npm run dev` in `frontend` in another. Then open the address that Vite prints. It passes API calls on to port 8000.

## Tests

| Part | Tests | Command |
|---|---|---|
| Server | 77 (97% coverage) | `cd backend`, `pip install -r requirements-dev.txt`, `pytest` |
| Web page | 10 | `cd frontend`, `npm test` |

The server tests fail if coverage drops below 90%. GitHub Actions runs all tests on every push, together with a linter, a security scan (Bandit), checks for known vulnerabilities (pip-audit, npm audit) and a Docker build.

## Settings

Set these in `backend/.env`.

| Name | Default | Meaning |
|---|---|---|
| `ADMIN_PASSWORD` | none | Required, at least 12 characters |
| `SESSION_HOURS` | `12` | How long a login lasts |
| `COOKIE_SECURE` | `false` | Set to `true` with HTTPS |
| `ALLOWED_HOSTS` | `localhost,127.0.0.1` | Host names the server answers to |
| `DATABASE_PATH` | `monitor.db` | SQLite file |
| `RETENTION_DAYS` | `30` | How long results are kept |
| `MAX_MONITORS` | `100` | Largest number of monitors |
| `MAX_PARALLEL_CHECKS` | `10` | Checks at the same time |
| `FAILURES_BEFORE_ALERT` | `2` | Failed checks in a row that count as an outage |
| `ALLOW_PRIVATE_TARGETS` | `false` | Allow addresses on your own network |
| `SMTP_HOST`, `SMTP_PORT` | empty, `587` | Mail server. An empty host turns email off |
| `SMTP_USERNAME`, `SMTP_PASSWORD` | empty | Mail login |
| `SMTP_STARTTLS` | `true` | Encrypt the mail connection |
| `ALERT_FROM`, `ALERT_TO` | empty | Sender and receiver of alerts |

To watch something on your own computer, such as `http://localhost:3000`, set `ALLOW_PRIVATE_TARGETS=true`.

## API

Everything except `health` and `login` needs the session cookie. Requests that change something also need the header `X-Requested-With: app`.

| Request | Purpose |
|---|---|
| `GET /api/health` | Server status |
| `POST /api/login`, `POST /api/logout` | Session |
| `GET /api/monitors`, `POST /api/monitors` | List, add |
| `PUT /api/monitors/<id>`, `DELETE /api/monitors/<id>` | Change, delete |
| `POST /api/monitors/<id>/check` | Check now |
| `GET /api/monitors/<id>/history?hours=24` | Results for 1, 24, 168 or 720 hours |

## Security

- **Internal services are protected (SSRF).** Private, local and cloud metadata addresses are refused. The server connects to the exact address it has checked, so changing DNS answers cannot get around this. Redirects are not followed.
- TLS certificates are always verified.
- The session cookie is `HttpOnly` and `SameSite=Strict`. Only a hash of it is stored.
- Login attempts are limited to 5 per minute and address.
- All SQL uses parameters, and security headers include a content security policy.

If other people should reach it, put it behind a reverse proxy that provides HTTPS, set `COOKIE_SECURE=true` and add the host name to `ALLOWED_HOSTS`. Replace `--no-proxy-headers` with `--forwarded-allow-ips=<address of the proxy>` so that login limits see the real visitor addresses.

## Project layout

```
backend/app/
  scheduler.py  runs checks when they are due
  checker.py    one HTTP check
  netguard.py   refuses internal addresses
  monitors.py   results, uptime and outages
  alerts.py     email
  auth.py       login and sessions
  main.py       API
frontend/src/   web page and its tests
```

## Limits

- Run one server process. Two would both do every check.
- Checks stop while your computer sleeps. For real monitoring, run it on a server that is always on.
- There is one administrator, without separate user accounts.
