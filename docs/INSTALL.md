# Installation and setup

## 1. Install

Requirements: Docker with Compose, `openssl`, 4 GB of memory for Docker (about 1 GB is used while running, more while building) and 10 GB of free disk.

```sh
scripts/generate-env.sh you@example.com
docker-compose up -d --build
docker-compose ps          # wait until api and worker are healthy
```

With newer Docker, type `docker compose` instead, and set `COMPOSE="docker compose"` when you run the backup scripts.

The first build downloads the search model, so it needs internet access. Database migrations run on every start.

To change a value in `.env`, edit it and run `docker-compose down && docker-compose up -d`. `OWNER_EMAIL` and `OWNER_PASSWORD` only create the first login. After that, change the password in **Settings > Logins**.

**Small server or little memory:** set `EMBEDDING_PROVIDER=hash`. This saves about 600 MB, but search then matches words instead of meaning, so a Hindi question will not find an English answer. Choose before adding content. If you switch later, press the refresh icon (circular arrows, owner login only) next to every document in **Knowledge base** and save each FAQ again.

## 2. Describe your business

| Where | What |
|---|---|
| Settings > Business | Name, logo, address, time zone, and type (choose *Medical* for clinics) |
| Settings > Services and prices | Unapproved prices are never told to customers |
| Settings > Hours and holidays | Opening hours, lunch breaks (two time ranges), holidays |
| Settings > Staff | People, rooms or chairs that can be booked, their hours and time off |
| Settings > Booking rules | Duration, gaps, notice, reminder times |
| Settings > AI assistant | Tone, languages, when to call staff |
| Knowledge base | FAQs, PDF, DOCX, text files, single web pages |

Scanned PDFs contain pictures, not text, so they cannot be read. Upload a text version.

## 3. Connect a language model

**Integrations > Language model**. Choose a provider, paste the key, save, then *Test saved settings*.

- **Anthropic** and **OpenAI**: paste an API key.
- **Other**: any service with an OpenAI-compatible API. For Ollama on the same computer, use `http://host.docker.internal:11434/v1`.

Enter your provider's current prices so the cost page is right. The filled-in prices can go out of date.

Customer messages are sent to the provider you choose. Search runs on your own server.

Voice messages need a transcription service (**Integrations > Voice messages**). Without one, customers are asked to type.

## 4. Connect WhatsApp

You need a public HTTPS address first: see [Deployment](DEPLOYMENT.md).

1. At [developers.facebook.com](https://developers.facebook.com), create a business app and add WhatsApp.
2. Add your phone number. A number used in the WhatsApp app must follow Meta's steps for moving or sharing it.
3. In Business settings, create a **system user**, give it access to the app and the WhatsApp account, and generate a permanent token with `whatsapp_business_messaging` and `whatsapp_business_management`.
4. In **Integrations > WhatsApp Cloud API**, enter the phone number ID, business account ID, access token and app secret (App settings > Basic). Press *Create verify token* and copy it.
5. In the Meta app, open the WhatsApp webhook settings. Enter `https://your-domain/webhook/whatsapp` and the verify token, then subscribe to **messages**.
6. Set the mode to **Live**, save, and press *Test saved settings*.
7. Send a message from another phone.

Going live turns the simulator off.

### Reminder template

Meta must approve a template before reminders can reach customers who have not written in the last 24 hours.

1. **Templates > New template**. The example is ready to use. Its name must match *Template name* in Settings > Booking rules.
2. *Submit to Meta*, wait, then *Sync with Meta*.
3. Add a Hindi version with the same name if you have Hindi-speaking customers.

Variables are filled in this order: customer, service, date and time, business name.

## 5. Connect Google Calendar (optional)

1. In [Google Cloud](https://console.cloud.google.com), enable the **Google Calendar API** and create a **service account** with a JSON key.
2. In Google Calendar, share your calendar with the service account's email and allow it to **make changes to events**.
3. In **Integrations > Google Calendar**, paste the calendar ID and the JSON, tick *Use Google Calendar*, save and test.

Busy events block booking, and new appointments appear in the calendar. Staff can each have their own calendar in Settings > Staff; share every one of them.

## 6. Connect a CRM (optional)

**Integrations > CRM** sends each new or changed lead as JSON to an address you choose, such as a Zapier, Make or n8n webhook. With a signing secret, check `X-Signature-256`: `sha256=` followed by the HMAC-SHA256 of the raw body.
