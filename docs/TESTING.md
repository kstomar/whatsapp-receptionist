# Testing

## Simulator walkthrough

Open **Simulator**. It builds the same signed messages Meta sends and runs them through the same code. Only the final send to WhatsApp is replaced.

| Try | Expect |
|---|---|
| `haircut ka price kitna hai?` | Hinglish reply with the approved price |
| The same after removing the approval | No price; your team will confirm |
| A question your FAQs answer | Your answer |
| A question they do not answer | Says it does not know, offers staff |
| `I want to book a haircut`, tap a time, give a name, *Yes, confirm* | Appointment on the Appointments page |
| `cancel my appointment` | Asks first, cancels after yes |
| *Send reminders now* after agreeing to reminders | A reminder |
| *Close the window*, then *Send reminders now* | Not sent without an approved template |
| `I want to talk to a person` | Chat in Human takeover, AI silent |
| Microphone button, or a PDF | Read and answered |
| `STOP` | Opted out |

Use a new number to be a new customer. You can connect a real language model while WhatsApp stays in simulator mode; this costs a little and shows real reply quality.

## Automated tests

Use throwaway databases, never your real one.

```sh
docker run -d --name receptionist-test-db -p 127.0.0.1:55432:5432 --tmpfs /var/lib/postgresql/data \
  -e POSTGRES_USER=test -e POSTGRES_PASSWORD=test -e POSTGRES_DB=test pgvector/pgvector:pg16
docker run -d --name receptionist-test-redis -p 127.0.0.1:56379:6379 redis:7-alpine

cd backend
python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
./run-tests.sh

docker rm -f receptionist-test-db receptionist-test-redis
```

These cover signatures, duplicates, locking, retries, double-booking, prices, consent, the messaging window, handover, permissions and file handling. Meta, Google and the language model providers are replaced by fakes.

Browser tests run against a started application. They change its settings and add test customers, so use a trial installation:

```sh
cd frontend
npm ci && npx playwright install chromium
E2E_EMAIL=you@example.com E2E_PASSWORD=... npm run test:e2e
```
