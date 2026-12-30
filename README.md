<p align="center">
  <img src="assets/readme/hero.svg" width="1200" alt="A robot, a fox and a drone carry a customer's WhatsApp message past a forged request, duplicate deliveries, a lost job, an unapproved price and a double booking. At the end the question is answered, the lead is saved, the appointment is booked and staff can take over. Beside them, an example chat shows a customer asking a haircut price and booking a visit." />
</p>

<div align="center">

# AI WhatsApp Receptionist

**A self-hosted WhatsApp receptionist for one business: it answers enquiries in English, Hindi and Hinglish, books appointments, and hands chats to your staff.**

[Quick start](#quick-start) · [How to use](#how-to-use) · [Configuration](#configuration) · [How it works](#how-it-works) · [Deploy](#deploy) · [Troubleshooting](#troubleshooting)

</div>

## What it does

- **Answers questions** from your services, opening hours, FAQs, documents and web pages. If the answer is not there, it says so and offers your staff.
- **Saves leads**: what the customer wants, and the details still missing.
- **Books, moves and cancels appointments**, but only after the customer confirms.
- **Sends reminders** to customers who agreed to get them.
- **Hands the chat to a person** when needed, and stays silent until you hand it back.
- **Stays within limits for clinics**: administrative help only, no medical advice.

You set everything about the business in the dashboard, not in code.

## Quick start

Try the whole workflow on your own computer. No API keys or WhatsApp account are needed.

**You need:** Docker with Compose, `git`, `openssl`, at least 4 GB of memory for Docker and 10 GB of free disk.

1. Get the code:

   ```sh
   git clone https://github.com/kstomar/whatsapp-receptionist.git
   cd whatsapp-receptionist
   ```

2. Create the settings file. This prints your first password, so copy it:

   ```sh
   scripts/generate-env.sh you@example.com
   ```

3. Build and start. The first build downloads a search model, so it needs internet access and takes a while:

   ```sh
   docker-compose up -d --build
   ```

4. Wait until `api` and `worker` show as healthy:

   ```sh
   docker-compose ps
   ```

5. Open http://localhost:3000 and sign in with the email and password from step 2.

You should now see the dashboard. Continue with the first three tasks below.

With newer Docker, type `docker compose` instead of `docker-compose`, and run the backup scripts with `COMPOSE="docker compose"` in front.

## How to use

### Describe your business

1. **Settings > Business**: name, address, time zone and type. Choose *Medical* for a clinic.
2. **Settings > Services and prices**: add a service and tick **Approve this price**. Customers are never told an unapproved price.
3. **Settings > Hours and holidays**, **Staff** and **Booking rules**: these decide which times are offered.
4. **Settings > AI assistant**: tone, languages, and when to call staff.

### Teach it your answers

In **Knowledge base**, add FAQs, upload PDF, DOCX or text files, or add single web pages. Scanned PDFs cannot be read. Use the **Test search** tab to see what the AI finds for a question.

### Test it as a customer

Open **Simulator** and send a message such as `haircut ka price kitna hai?`. It uses the same code as real WhatsApp messages; only the final send is replaced.

At first it uses an offline test model that matches keywords. This exercises the whole workflow, but does not show how well a real model writes or understands. More to try: [Testing](docs/TESTING.md).

### Connect a language model

In **Integrations > Language model**, choose a provider, paste the key, press **Save**, then **Test saved settings**. You can use Anthropic, OpenAI or any service with an OpenAI-compatible API, such as Ollama. Customer messages are sent to the provider you choose.

### Connect WhatsApp

You need a public HTTPS address first: see [Deploy](#deploy).

1. At [developers.facebook.com](https://developers.facebook.com), create a business app, add WhatsApp and add your phone number.
2. In Meta's Business settings, create a **system user** with access to the app and the WhatsApp account. Generate a permanent token with `whatsapp_business_messaging` and `whatsapp_business_management`.
3. In **Integrations > WhatsApp Cloud API**, enter the phone number ID, business account ID, access token and app secret. Press **Create verify token** and copy it.
4. In the Meta app's webhook settings, enter `https://your-domain/webhook/whatsapp` and the verify token. Subscribe to **messages**.
5. Set **Mode** to **Live**, press **Save**, then **Test saved settings**. This turns the simulator off.
6. Send a message from another phone.

To remind customers who have not written in the last 24 hours, you also need a template approved by Meta: **Templates > New template**, **Submit to Meta**, wait, then **Sync with Meta**. Its name must match **Template name** in **Settings > Booking rules**.

### Take over a chat

Chats that need a person appear in **Human takeover**. You can also open any chat in **Conversations** and press **Take over**. The AI stays silent until you press **Hand back to AI**. The dashboard does not send alerts to phones, so someone must watch this page.

Optional: [Google Calendar](docs/INSTALL.md#5-connect-google-calendar-optional), [a CRM](docs/INSTALL.md#6-connect-a-crm-optional) and [voice messages](docs/INSTALL.md#3-connect-a-language-model).

## Configuration

### Environment file

`scripts/generate-env.sh you@example.com` creates `.env` and fills in every required value. It never overwrites an existing file. To make a value yourself, use the command in the table.

`.env` is ignored by git. Never commit it, and keep a copy somewhere safe.

| Required | How to make it | If you change it later |
|---|---|---|
| `POSTGRES_PASSWORD` | `openssl rand -hex 24` | The app can no longer sign in to the database, which keeps the password it was created with |
| `SECRET_KEY` | `openssl rand -hex 32` (at least 32 characters) | Everyone is signed out |
| `ENCRYPTION_KEY` | `openssl rand -base64 32 \| tr '+/' '-_'` | Saved API keys cannot be read and must be entered again |
| `OWNER_EMAIL` | Your email address | Nothing: only creates the first login |
| `OWNER_PASSWORD` | `openssl rand -hex 10` (at least 10 characters) | Nothing: change it in **Settings > Logins** |

<details>
<summary><b>Optional settings</b></summary>

| Variable | Default | What it does |
|---|---|---|
| `DOMAIN` | `localhost` | Host name for HTTPS, such as `chat.example.com`, without `https://` |
| `COOKIE_SECURE` | `false` | Set to `true` with HTTPS. Sign-in then fails over plain HTTP |
| `WEB_BIND` | `127.0.0.1` | Address the dashboard listens on |
| `WEB_PORT` | `3000` | Port the dashboard listens on |
| `ENABLE_SIMULATOR` | `true` | Turns the simulator on or off |
| `EMBEDDING_PROVIDER` | `local` | `local` searches by meaning. `hash` saves about 600 MB of memory but only matches words. Choose before adding content |
| `MAX_UPLOAD_MB` | `20` | Largest upload. The included HTTPS proxy stops requests above 25 MB |
| `ALLOW_PRIVATE_URLS` | `false` | Lets the knowledge base read web pages from private network addresses |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR` |

</details>

After any change, restart (add `--profile https` after `docker-compose` in both commands if you use it):

```sh
docker-compose down && docker-compose up -d
```

### Keys entered in the dashboard

These do not go in `.env`. Enter them in **Integrations**, where they are stored encrypted.

| Key | Where to get it |
|---|---|
| Language model | Your provider's website, such as [Anthropic](https://platform.claude.com) or [OpenAI](https://platform.openai.com/api-keys). Providers usually charge for use |
| WhatsApp access token and app secret | Your Meta app: see [Connect WhatsApp](#connect-whatsapp). The app secret is under App settings > Basic. Meta charges for some messages |
| WhatsApp verify token | Press **Create verify token**. It is shown once |
| Voice messages (optional) | Any service with OpenAI's transcription API |
| Google Calendar (optional) | A service account JSON key from [Google Cloud](https://console.cloud.google.com) |
| CRM signing secret (optional) | Your choice, such as the output of `openssl rand -hex 32` |

## How it works

1. **Check the sender.** The webhook refuses any message without a valid signature (`backend/app/security.py`).
2. **Store it once.** WhatsApp can deliver a message twice. The second copy is dropped (`backend/app/services/intake.py`).
3. **Find lost work.** A background worker handles each chat, one job at a time. Every minute it looks for messages left unfinished, for example after a restart, and queues them again (`backend/app/worker.py`).
4. **Understand and act.** The agents below answer, book or call staff.
5. **Check the reply.** A model-written reply with an unapproved price is replaced before it is sent (`backend/app/agents/guard.py`).
6. **One booking per slot.** The database refuses overlapping appointments for the same staff member (`backend/app/models.py`).
7. **Send.** Replies are stored first, then sent to WhatsApp in order (`backend/app/services/outbox.py`).

| Agent | Job |
|---|---|
| Intent Detection | What the customer wants, and any service, date or name they gave |
| Knowledge Retrieval | Finds passages by meaning and by keyword |
| Conversation | Writes the reply from those passages and your settings |
| Lead Capture | Saves requirements and asks for missing details |
| Appointment Booking | Offers free times, then books, moves or cancels after confirmation |
| Human Handoff | Passes the chat to staff and silences the AI |
| Conversation Summary | Short summary for staff |

Rules that do not depend on the language model:

- **Prices** come only from services you approved, or amounts you wrote in an FAQ. Prices found in uploaded documents are never quoted.
- **Times** come only from the calendar. If Google Calendar cannot be reached, no times are offered and staff are called in.
- **Bookings** change only after a clear yes or a tapped button for that exact proposal.
- **Reminders** go only to customers who agreed. After 24 hours without a customer message, only approved templates are sent. STOP is always obeyed.
- **Medical businesses** get administrative help only. Requests for medical advice go to staff, and emergencies are pointed to your emergency number. The rules catch common wording, not every possible message, so review conversations regularly.

## Deploy

**You need:** a Linux server with 4 GB of memory and 20 GB of disk, Docker with Compose, `git`, `openssl`, and a domain name pointing to the server. Open ports 80 and 443 for the app.

1. On the server, get the code and create the settings file:

   ```sh
   git clone https://github.com/kstomar/whatsapp-receptionist.git
   cd whatsapp-receptionist
   scripts/generate-env.sh you@example.com
   ```

2. Edit `.env` and set your domain:

   ```
   DOMAIN=chat.example.com
   COOKIE_SECURE=true
   ```

3. Start with HTTPS. Caddy gets and renews the certificate:

   ```sh
   docker-compose --profile https up -d --build
   ```

4. Check that `api` and `worker` are healthy, then open `https://chat.example.com` and sign in:

   ```sh
   docker-compose --profile https ps
   ```

Use `--profile https` in later `up` and `down` commands too. If you already run a proxy, see [Deployment](docs/DEPLOYMENT.md#https).

### Before going live

- [ ] First password changed, and one login per person
- [ ] Copy of `.env` stored somewhere safe, away from the server
- [ ] Every service price checked and approved; hours, holidays and staff time off entered
- [ ] A real language model connected, and 20 typical questions tried in the simulator in each language you support
- [ ] Reminder template approved
- [ ] Privacy notice on your website covers WhatsApp and your AI provider
- [ ] Nightly backup running, and one restore tried
- [ ] Someone watches **Human takeover** during opening hours

Also read [WhatsApp's rules](docs/DEPLOYMENT.md#whatsapp-rules) and the notes on [clinics and personal data](docs/DEPLOYMENT.md#clinics-and-personal-data).

## Backup and update

**Back up** the database and uploaded files. This writes to `backups/` and keeps the newest 14:

```sh
scripts/backup.sh
```

Backups contain customer conversations and are **not encrypted**. They do not contain `.env`: without the same `ENCRYPTION_KEY`, saved API keys must be entered again. Copy both to another machine. To run it every night, see [Backups](docs/DEPLOYMENT.md#backups).

**Restore.** Warning: this deletes all current data and replaces it with the backup. It asks first.

```sh
scripts/restore.sh backups/FILE.tar.gz
```

**Update.** Back up first. Leave out `--profile https` if you do not use it. Database migrations run on start.

```sh
scripts/backup.sh
git pull
docker-compose --profile https build
docker-compose --profile https up -d
```

## Troubleshooting

| Problem | Check |
|---|---|
| Is it running? | `docker-compose ps` and `docker-compose logs --tail=100 api worker` |
| Messages do not arrive | Webhook address and verify token in Meta, *messages* subscribed, app secret correct |
| Messages arrive, no reply | Worker healthy? Chat in **Human takeover**? AI turned on? |
| Worker keeps restarting | Not enough memory. Give Docker 4 GB or set `EMBEDDING_PROVIDER=hash` |
| "Failed" under a message | The reason is shown next to it |
| AI says it has no information | **Knowledge base > Test search** shows what it can find |
| No times offered | Hours, staff, minimum notice, holidays, Google Calendar test |
| Sign-in does not stick | `COOKIE_SECURE=true` needs https |
| "Too many attempts" | Wait 15 minutes |

## Develop and test

The backend uses Python 3.12 and the dashboard Node 22. Tests need PostgreSQL with pgvector, and Redis. Use throwaway databases, never your real one:

```sh
docker run -d --name receptionist-test-db -p 127.0.0.1:55432:5432 --tmpfs /var/lib/postgresql/data \
  -e POSTGRES_USER=test -e POSTGRES_PASSWORD=test -e POSTGRES_DB=test pgvector/pgvector:pg16
docker run -d --name receptionist-test-redis -p 127.0.0.1:56379:6379 redis:7-alpine

cd backend
python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
./run-tests.sh

docker rm -f receptionist-test-db receptionist-test-redis
```

Browser tests are in [Testing](docs/TESTING.md#automated-tests).

```
backend/    FastAPI, LangGraph, worker, migrations, tests
frontend/   Next.js dashboard and browser tests
scripts/    generate-env, backup, restore
deploy/     HTTPS proxy settings
docs/       Guides
assets/     README picture and the story it is built from
```

Full guides: [Installation and setup](docs/INSTALL.md) · [Deployment](docs/DEPLOYMENT.md) · [Testing](docs/TESTING.md)

<div align="center">

**Thank you for visiting.**

</div>
