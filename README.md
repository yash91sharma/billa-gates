<p align="center">
  <img src="frontend/src/assets/billa.png" alt="Billa-Gates logo" width="120" />
</p>

# Billa-Gates

A web app for scheduled [restic](https://restic.net/) backups — create
backup jobs, run them on a schedule, apply retention, verify integrity, and get
notified.

> I have used AI tools (Claude Code, Antigravity). I use it to back up my NAS (photos,
> documents, logs). Please test (backup restore) for your own setup before relying on it, and
> open an issue if you find a bug.

![Dashboard](frontend/screenshots/pages/Dashboard.png)

## Features

- **Scheduled backups** — cron expressions or intervals (`30m`, `6h`, `1d`).
- **Retention** — `restic forget` runs after every backup; `restic prune` runs when you click
  **Prune Old Files** on the job page.
- **Integrity checks** — `restic check` (structural, subset or full) on demand from the job page.
- **Snapshots and run history** — read live from restic, alongside the exact restic commands each
  job runs.
- **Destinations page** — total, used and free space per backup drive.
- **Encrypted Web Push notifications** — end-to-end encrypted (RFC 8291) browser and PWA alerts per
  device with deep links to run details; no external ntfy server required.
- **Authentication & passkeys** — single-admin Argon2id password + TOTP MFA, fingerprint / Face ID
  passkey sign-in on desktop and mobile PWA, per-tab 5-minute idle lock, and a mobile app-switcher
  privacy cover.
- **Secrets encrypted at rest** — repository passwords, TOTP secrets, VAPID keys, and push
  subscriptions encrypted with scrypt + Fernet when `BG_SECRET_KEY` is configured.
- **Single container** — one image serves the API and the UI; state is one SQLite file.

## Screenshots

| Jobs                                         | Job detail                                              | Settings                                             |
| -------------------------------------------- | ------------------------------------------------------- | ---------------------------------------------------- |
| ![Jobs](frontend/screenshots/pages/Jobs.png) | ![Job detail](frontend/screenshots/pages/JobDetail.png) | ![Settings](frontend/screenshots/pages/Settings.png) |

## Deploy

Published images (`yash91sharma/billa-gates`) are **arm64 only**. For amd64, build your own —
see [deployment.md](deployment.md).

### 1. Mark your folders

Billa-Gates refuses to back up from, or to, a folder without a `.billa_gates_check` file at its
root. This is how a mounted drive is told apart from the empty directory a detached drive leaves
behind — without it, a missing drive would produce an empty snapshot and retention would then
delete the real ones.

```bash
touch /path/to/documents/.billa_gates_check     # every source
touch /path/to/backup-drive/.billa_gates_check  # every destination
```

Create the file on the drive or share itself, not on an empty mountpoint. If a run later fails
with a missing-sentinel error, the mount has most likely dropped, and check it before recreating the
file.

### 2. Start the container

```bash
mkdir -p billa-gates/data && cd billa-gates
```

Generate a random secret key to encrypt stored repository passwords, TOTP secrets, VAPID keys, and
push subscriptions at rest:

```bash
openssl rand -base64 32
```

`docker-compose.yml`:

```yaml
services:
  billa-gates:
    image: yash91sharma/billa-gates:latest
    container_name: billa-gates
    ports:
      - '127.0.0.1:12345:12345' # put behind an HTTPS reverse proxy (Traefik, Caddy, Tailscale Serve)
    environment:
      - TZ=America/Los_Angeles # timezone for cron schedules
      - BG_SECRET_KEY=replace-with-openssl-rand-base64-32 # or use BG_SECRET_KEY_FILE=/run/secrets/bg_key
    read_only: true
    tmpfs:
      - /tmp
    security_opt:
      - no-new-privileges:true
    volumes:
      # Sources (read-only): one line per folder to back up.
      # The label after /sources/ is what the UI shows.
      - /path/to/documents:/sources/documents:ro
      # - /path/to/photos:/sources/photos:ro

      # Destinations (read-write): your backup drives.
      # Each job gets its own restic repository at /destinations/{label}/{job name}.
      - /path/to/backup-drive:/destinations/main

      # App state: SQLite DB and restic cache. Keep the /app/data side as is.
      - ./data:/app/data

      # Optional: an empty folder to restore into from inside the container
      # (see Restore). Without it, the job page only offers restoring on the host.
      # - /path/to/restore-space:/restore
    restart: unless-stopped
```

```bash
docker compose up -d
```

### 3. First-time setup, passkeys & Web Push

Session cookies are marked `Secure`, and WebAuthn passkeys and Web Push require a secure context
(HTTPS, or `http://localhost` for local testing). Serve Billa-Gates behind an HTTPS reverse proxy
such as Traefik, Caddy, Nginx, or Tailscale Serve.

1. Read the one-time setup token from the container logs:

   ```bash
   docker logs billa-gates
   ```

2. Open `https://<your-host>` — you will land on **First-time setup**.
3. Enter the setup token, choose an admin password (12+ characters), and scan the TOTP QR code with
   your authenticator app.
4. Once signed in, open **Settings** to:
   - Register a **passkey** (Touch ID, Face ID, or fingerprint) for automatic sign-in on desktop and
     mobile PWA (once enrolled or used on a device, the sign-in screen prompts automatically; toggle
     **Prompt automatically on this device** in Settings at any time).
   - Enable **Web Push notifications** on this device (on iOS, install the app to your Home Screen
     first via Safari's Share menu) and send a test alert.

A job backs up a whole source mount. To back up a subfolder, mount it as its own source.

### Account recovery & session CLI

If you lose your password or authenticator app, or want to sign out every open browser tab:

```bash
# Reset admin credentials (also clears passkeys, active sessions, and push subscriptions)
# and print a new one-time setup token on next restart:
docker exec billa-gates python -m app.cli reset-admin

# Sign out all active sessions immediately:
docker exec billa-gates python -m app.cli revoke-sessions
```

### Upgrading from v1.x

`v2.0.0` removes ntfy in favor of built-in encrypted Web Push notifications and adds mandatory
single-admin authentication. Existing backup jobs, schedules, and run history migrate automatically:

1. Set `BG_SECRET_KEY` (or `BG_SECRET_KEY_FILE`) in your compose file — existing job passwords are
   encrypted automatically on startup.
2. Put Billa-Gates behind HTTPS, start `v2.0.0`, and complete **First-time setup** using the token
   printed in `docker logs billa-gates`.
3. Enable **Web Push notifications** in **Settings** on each device you want to alert.

## Restore

Billa-Gates does not restore; restic does. Each job's repository is a plain restic repository: a
folder named after the job, at the top level of its backup drive. The **Restore** card on the job
page shows the commands below for that job, with every path filled in and quoted.

**On the NAS, or any Linux computer with the drive attached.** This works even if the app is gone.
Needs restic 0.16 or newer.

```bash
sudo restic -r '/path/to/backup-drive/<job name>' snapshots
sudo restic -r '/path/to/backup-drive/<job name>' restore 'latest:/sources/<source>' \
     --target '/path/to/empty-folder' --sparse
```

- `/path/to/backup-drive` is the left side of the drive's line in `docker-compose.yml`. That folder
  holds a `.billa_gates_check` file and one folder per job; the job's folder contains `config`,
  `data/`, `index/`, `keys/`, `locks/` and `snapshots/`.
- restic asks for the job's password. The app never shows it again, so keep a copy somewhere other
  than the NAS.
- `sudo`, because the container writes the repository as root and readable only by root. Running as
  root also restores the original file owners.
- `latest:/sources/<source>` restores that folder's contents straight into the target. For an older
  version, use a snapshot ID from the list instead of `latest`. If the drive is mounted read-only,
  add `--no-lock`.

**Inside the container**, only if a folder is mounted at `/restore` (the optional line in the
compose file above). Otherwise the restored files land on the container's own disk and disappear
when the container is recreated.

```bash
docker exec -it billa-gates sh
restic -r '/destinations/main/<job name>' snapshots
restic -r '/destinations/main/<job name>' restore 'latest:/sources/<source>' \
     --target '/restore/<job name>' --sparse
```

**On macOS or Windows**, use restic only to pick out individual files. Those filesystems treat
names that differ only in upper/lower case, or in how an accented letter is encoded, as the same
file, so a full restore keeps one and drops the other without any error. Restore whole folders on
Linux.

## Losing the database or a job

The repository path is derived from the job, not from the database. If `data/` is lost or a job
is deleted by mistake, create a job with the same **name**, **destination** and **password**: it
adopts the existing repository with every snapshot intact and retention still applying. That is
also why those three fields cannot be changed after creation.

Deleting a job leaves its repository on disk unless you tick **Also permanently delete the
repository** in the delete dialog.

## Destinations page

Figures are read from the filesystem when the page loads and again after every run — nothing is
stored.

- **Free** is what a backup can actually write and matches `df`'s `Avail`. Used + free is less
  than total because filesystems reserve blocks.
- The percentage is measured against total, so it reads a few points lower than `df`'s `Use%`. A
  drive can be 95% used with zero bytes free — plan against **Free**.
- Two labels on one drive are marked and not summed. restic deduplicates and compresses, so a
  source larger than the free space may still fit.

## Quirks

- **Interval schedules reset on restart.** `30m` / `6h` / `1d` count from application start, not
  from the last run. If the container restarts often, use a cron schedule instead.
- **One process, one worker.** Overlapping runs on a repository are prevented with in-memory
  locks. Running multiple Uvicorn workers or container replicas bypasses them and lets two
  processes write to the same repository at once.

## License

[MIT](LICENSE)
