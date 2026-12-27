# Paper Folk on a VPS

This runs Paper Folk for family and friends on a small rented server, such as a Hostinger KVM 2. It has three parts, all in [`compose.yml`](compose.yml):

- **Caddy:** the only part open to the internet. It gets and renews the HTTPS certificate by itself.
- **Paper Folk** in public mode: people sign in, and each person has their own calendars, cards and photos.
- **A nightly backup:** restic encrypts everything before uploading it to Backblaze B2 or Cloudflare R2.

Public mode arrives in the release after 1.6.1. Until that's out, `latest` doesn't have it: build the image from `main`, or wait for the release.

Other projects can share the server. Each gets its own subdomain; see [More projects on the same server](#more-projects-on-the-same-server).

## What you need

- **A VPS** with 2 vCPUs and 8 GB of memory: Hostinger **KVM 2**, or similar. 4 GB works for Paper Folk alone. Choose the **Ubuntu 24.04 with Docker** template, or plain Ubuntu and then [install Docker](https://docs.docker.com/engine/install/ubuntu/).
- **A domain name.** Add an **A record** for a subdomain, such as `folk.example.com`, pointing to the VPS's IP address. Check it with `dig +short folk.example.com` before you start: Caddy can't get a certificate until it points at the server.
- **A storage bucket for backups** (pennies a month at family size):
  - **Backblaze B2:** create a **private** bucket, then **Application Keys → Add a New Application Key**, limited to that bucket. Note the `keyID`, the `applicationKey` and the bucket's **Endpoint**, such as `s3.eu-central-003.backblazeb2.com`.
  - **Cloudflare R2:** create a bucket, then **Manage R2 API tokens → Create API token** with **Object Read & Write** on that bucket. Note the access key ID, the secret and the S3 endpoint, `https://<account-id>.r2.cloudflarestorage.com`.

## 1. Secure the server

Log in as root once, then:

```sh
adduser folk && usermod -aG sudo,docker folk     # your everyday user
# copy your SSH key to it (from your own computer): ssh-copy-id folk@SERVER_IP
```

Then, in Hostinger's **Firewall** (or with `ufw`), allow only **22** (SSH), **80** and **443** (TCP), and **443** (UDP). Turn off password logins for SSH once your key works (`PasswordAuthentication no` in `/etc/ssh/sshd_config`).

Docker opens the ports a container publishes even past `ufw`, so this set-up publishes only Caddy's 80 and 443. Paper Folk itself is reachable only through Caddy.

## 2. Copy the files and fill in `.env`

As your everyday user:

```sh
mkdir -p ~/paper-folk && cd ~/paper-folk
for f in compose.yml Caddyfile backup.sh .env.example; do
  curl -fsSLO "https://raw.githubusercontent.com/welshstew/paper-folk/main/deploy/vps/$f"
done
cp .env.example .env && chmod 600 .env
id                    # note your uid and gid for PUID and PGID
openssl rand -base64 32   # a backup password: put it in .env and in your password manager
nano .env
```

In `.env`, set `DOMAIN`, `PUID` and `PGID`, and the backup settings (`RESTIC_REPOSITORY`, `BACKUP_KEY_ID`, `BACKUP_SECRET` and `RESTIC_PASSWORD`). The file explains each one. `RESTIC_REPOSITORY` is `s3:` then the endpoint, then the bucket name:

```
RESTIC_REPOSITORY=s3:https://s3.eu-central-003.backblazeb2.com/my-folk-backups
```

**Keep the backup password safe somewhere else too.** Without it, the backups can never be read, not even by you.

## 3. Start it

```sh
docker compose up -d
docker compose logs paper-folk | grep setup
```

The log shows **Open /setup?token=… to create the admin account**. Open `https://folk.example.com/setup?token=…` and create your account. The link works once.

Then open **Settings → People and limits** to invite people, choose their storage, and decide how AI pictures work. The [README's public mode section](../../README.md#running-it-for-other-people-public-mode) has the details, including Google sign-in.

## 4. Check the backup

Run one backup now, instead of waiting for the night:

```sh
docker compose exec backup sh /backup.sh now
docker compose exec backup restic snapshots
```

The backup covers `data/config`: settings, accounts, every person's calendars and uploaded photos. It skips the cache, which Paper Folk rebuilds, and `data/output`, which holds exports that can be made again. It keeps 7 daily, 4 weekly and 12 monthly snapshots. `docker compose logs backup` shows each night's result.

### Restoring

To get everything back, on this server or a new one with the same `.env`:

```sh
docker compose stop paper-folk
docker compose run --rm --entrypoint restic -v "$PWD/restore:/restore" backup restore latest --target /restore
# check restore/data/config, then put it in place:
sudo mv data/config data/config.old && sudo mv restore/data/config data/config
docker compose start paper-folk
```

To get back one person's files from last week, list the snapshots with `docker compose exec backup restic snapshots`, then use the restore command above with that snapshot's ID in place of `latest`, and add `--include /data/config/users/<id>`.

Hostinger's own weekly server backups are a useful extra, but they only run weekly and they're kept with the same company.

## Updating

```sh
cd ~/paper-folk
docker compose pull && docker compose up -d
docker image prune -f
```

To choose when versions change, set `PAPER_FOLK_TAG` in `.env` to a version, such as `1.7.0`, instead of `latest`. Ubuntu's own updates install by themselves (`unattended-upgrades`). Reboot now and then; every container starts again by itself.

## AI pictures

On a public install, people use **their own AI keys** by default and pay for their own pictures. Your keys are shared only if you choose to share them, and then up to a monthly allowance per person. Everything is set on **People and limits**.

You can also leave AI switched off. Paper Folk works fully without it.

A ComfyUI server at home can work too, if the VPS joins your Tailscale network. I wouldn't do it for people outside your household: it handles one picture at a time, it works only while the home server is on, and their photos would pass through your home.

## More projects on the same server

Each project is one more service in `compose.yml` and one more site block in the `Caddyfile`:

1. Add an A record for its subdomain, such as `thing2.example.com`.
2. Add its service to `compose.yml`, without `ports:`, so only Caddy can reach it.
3. Add a block to the `Caddyfile`:
   ```
   thing2.example.com {
   	reverse_proxy thing2:3000
   }
   ```
4. Run `docker compose up -d && docker compose restart caddy`.

A static site needs no service of its own: mount its folder into Caddy and use `root * /srv/thing2` with `file_server`.

`PAPER_FOLK_MEMORY` (3 GB by default) caps Paper Folk's memory, so a busy PDF export can't starve your other projects.

## Before you invite people

- **Privacy:** you'll hold other families' photos and birthdays. In the UK, that makes you responsible for them under data protection law. A short page saying what's kept, where, for how long, and how to delete it covers the basics. Paper Folk already has **Download your data** and **Delete my account** on each person's Settings.
- **Costs:** a KVM 2 costs about $9 a month at first and about $15 after the intro period, plus pennies for backups. A support link (`SUPPORT_URL` in `.env`) shows your Buy Me a Coffee page in the footer.
