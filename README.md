# AI WhatsApp Receptionist

A self-hosted receptionist for one business. It answers WhatsApp enquiries in English, Hindi and Hinglish, captures leads, books appointments and hands chats to your staff. Everything about the business is set in the dashboard, not in code.

## Try it in five minutes

You need Docker with at least 4 GB of memory and 10 GB of free disk. No API keys are needed.

```sh
scripts/generate-env.sh you@example.com   # prints your first password
docker-compose up -d --build
```

Open http://localhost:3000, sign in, then:

1. **Settings > Services and prices**: add a service and tick *Approve this price*.
2. **Knowledge base**: add a few FAQs or upload a PDF.
3. **Simulator**: chat as a customer.

The simulator uses an offline test model that matches keywords. It exercises the whole workflow, but does not show how well a real model writes or understands.

## Guides

- [Installation and setup](docs/INSTALL.md): business settings, language model, WhatsApp, Google Calendar
- [Deployment](docs/DEPLOYMENT.md): server, HTTPS, going live, backups, updates, troubleshooting
- [Testing](docs/TESTING.md): simulator walkthrough and automated tests

## How a message is handled

```
WhatsApp -> webhook: check signature, drop duplicates, store -> job queue
         -> lock the conversation -> LangGraph agents -> outbox -> WhatsApp
```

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

- **Prices** come only from services you approved, or amounts you wrote in an FAQ. Prices found in uploaded documents are never quoted. A reply containing any other price is replaced before it is sent.
- **Times** come only from the calendar. If Google Calendar cannot be reached, no times are offered and staff are called in.
- **Bookings** change only after a clear yes or a tapped button for that exact proposal. The database itself refuses overlapping appointments.
- **Reminders** go only to customers who agreed. After 24 hours without a customer message, only approved templates are sent. STOP is always obeyed.
- **Medical businesses** get administrative help only. Requests for medical advice go to staff, and emergencies are pointed to your emergency number.

## Layout

```
backend/    FastAPI, LangGraph, worker, migrations, tests
frontend/   Next.js dashboard and browser tests
scripts/    generate-env, backup, restore
deploy/     HTTPS proxy settings
docs/       Guides
```
