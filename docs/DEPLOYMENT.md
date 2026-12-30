# Deployment

## Server

A Linux server with 4 GB of memory, 20 GB of disk, Docker with Compose, and a domain name pointing to it. Open ports 80 and 443 only. The database and Redis are not reachable from outside.

## HTTPS

Copy the project to the server, then:

```sh
scripts/generate-env.sh you@example.com
```

In `.env` set:

```
DOMAIN=chat.example.com
COOKIE_SECURE=true
```

```sh
docker-compose --profile https up -d --build
```

Caddy gets and renews the certificate. Use `--profile https` in later `up` and `down` commands too.

If you already run a proxy, leave the profile out and forward your domain to `127.0.0.1:3000`. It must pass request bodies unchanged, or signature checks fail. Allow uploads of 25 MB.

## Before going live

- [ ] First password changed, and one login per person
- [ ] Copy of `.env` stored somewhere safe, away from the server
- [ ] Every service price checked and approved
- [ ] Hours, holidays and staff time off entered
- [ ] A real language model connected, and 20 typical questions tried in the simulator in each language you support
- [ ] Reminder template approved
- [ ] Privacy notice on your website covers WhatsApp and your AI provider
- [ ] Nightly backup running, and one restore tried
- [ ] Someone watches **Human takeover** during opening hours. The dashboard does not send alerts to phones.

## WhatsApp rules

These are Meta's rules, and Meta changes them. Read the current [WhatsApp Business Messaging Policy](https://business.whatsapp.com/policy) before launch.

- **24-hour window:** free-form replies are allowed for 24 hours after the customer's last message. After that, only approved templates. The app enforces this.
- **Opt-in:** customers must agree before you message them first. The AI asks after a booking. Staff can record agreement given another way on the customer's page, with its source.
- **Opt-out:** STOP and similar words block reminders and templates.
- **AI use:** Meta does not allow general-purpose chatbots on its business API. This app is for your own business's enquiries. Keep it to that.
- **Reaching a person:** customers can always ask for staff.
- **Charges:** Meta bills some messages. See its current price list.

## Clinics and personal data

Choose *Medical* in Settings > Business. This limits the AI to bookings, timings, location and similar questions. It is not a medical device and must not be used for triage. The rules catch common wording, not every possible message, so review conversations regularly.

Messages and files can contain health details. Check what your local law requires (in India, the Digital Personal Data Protection Act), including your agreement with the AI provider. To delete a person's data, use *Erase customer* on their page. Older backups still contain it until they are removed.

## Backups

```sh
scripts/backup.sh                    # writes to backups/, keeps the newest 14
scripts/restore.sh backups/FILE.tar.gz   # replaces ALL current data, asks first
```

Nightly, with `crontab -e`:

```
0 2 * * * cd /opt/whatsapp-receptionist && scripts/backup.sh >> backups/backup.log 2>&1
```

Create the `backups` folder first, and copy it to another machine. Backups contain customer conversations and are **not encrypted**.

Backups do not contain `.env`. Without the same `ENCRYPTION_KEY`, saved API keys cannot be read and must be entered again.

To move servers: install on the new one with your old `.env`, start it, then restore.

## Updates

```sh
scripts/backup.sh
git pull
docker-compose --profile https build
docker-compose --profile https up -d
```

Leave out `--profile https` if you use your own proxy. If you copied the project without git, copy the new version over it instead of running `git pull`, and keep your `.env` and `backups` folder.

## Troubleshooting

| Problem | Check |
|---|---|
| Is it running? | `docker-compose ps` and `docker-compose logs --tail=100 api worker` |
| Messages do not arrive | Webhook address and verify token in Meta, *messages* subscribed, app secret correct |
| Messages arrive, no reply | Worker healthy? Chat in Human takeover? AI turned on? |
| Worker keeps restarting | Not enough memory. Give Docker 4 GB or set `EMBEDDING_PROVIDER=hash` |
| "Failed" under a message | The reason is shown next to it |
| AI says it has no information | Knowledge base > Test search shows what it can find |
| No times offered | Hours, staff, minimum notice, holidays, Google Calendar test |
| Sign-in does not stick | `COOKIE_SECURE=true` needs https |
| "Too many attempts" | Wait 15 minutes |
