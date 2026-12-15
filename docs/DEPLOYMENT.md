# Putting the LMS on a live server

This guide sets up the LMS on one small Linux server (a "VPS") with PostgreSQL, HTTPS, email,
nightly backups and the daily jobs. It takes an afternoon. You need:

- A **domain name** for the site, e.g. `lms.rlst.org` (you add one DNS record).
- A **VPS running Ubuntu 24.04 LTS** with at least 2 GB of memory and 25 GB of disk. DigitalOcean, Linode/Akamai,
  Vultr and Hetzner all sell these; pick one in the US and turn on the provider's own **weekly backups/snapshots** too.
- An **email account that can send mail by SMTP** (for password-reset links), e.g. a Google Workspace or Microsoft 365
  mailbox for the school, or a sending service such as Postmark or Amazon SES.

The site holds student records protected by **FERPA**. Keep the server updated, use HTTPS only, give staff only the roles
they need, and never email database backups.

> Commands in grey boxes are typed on the server unless the box says "on your Mac".
> Replace `lms.rlst.org` with your real address everywhere.

## 1. Point the domain at the server

In your domain's DNS settings, add an **A record**: name `lms` (or whatever you chose), value = the server's IP address.
It can take up to an hour to work. Check on your Mac with `ping lms.rlst.org`.

## 2. First login and basic security

On your Mac: `ssh root@SERVER-IP`, then on the server:

```
apt update && apt upgrade -y
apt install -y python3 python3-venv python3-dev build-essential git nginx postgresql certbot python3-certbot-nginx ufw
adduser rlst                       # the account the site runs as; choose a strong password
usermod -aG sudo rlst
ufw allow OpenSSH && ufw allow 'Nginx Full' && ufw enable
dpkg-reconfigure -plow unattended-upgrades   # answer Yes: security updates install themselves
timedatectl set-timezone America/New_York
```

## 3. PostgreSQL

```
sudo -u postgres psql
```
Then, inside `psql` (choose your own password and keep it in your password manager):
```
CREATE USER rlst WITH PASSWORD 'choose-a-long-password';
CREATE DATABASE rlst_lms OWNER rlst;
\q
```

## 4. The code

```
su - rlst
git clone https://github.com/OG-3-OG/rest_lms.git
cd rest_lms
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
mkdir -p /home/rlst/media /home/rlst/backups
```

## 5. The settings file

Make the server's own `.env` (never copy the one from your Mac):

```
cp .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(50))"     # copy the output
nano .env
```

Set these lines (Ctrl+O, Return to save; Ctrl+X to leave):

```
DJANGO_DEBUG=False
DJANGO_SECRET_KEY=paste-the-long-random-string
DJANGO_ALLOWED_HOSTS=lms.rlst.org
DJANGO_CSRF_TRUSTED_ORIGINS=https://lms.rlst.org
DATABASE_URL=postgres://rlst:choose-a-long-password@localhost:5432/rlst_lms
DJANGO_MEDIA_ROOT=/home/rlst/media
EMAIL_HOST=smtp.your-provider.com
EMAIL_PORT=587
EMAIL_HOST_USER=lms@rlst.org
EMAIL_HOST_PASSWORD=the-app-password
EMAIL_USE_TLS=True
DEFAULT_FROM_EMAIL=Redeeming Love School of Theology <lms@rlst.org>
STRIPE_SECRET_KEY=
STRIPE_WEBHOOK_SECRET=
```

Then lock the file so only the site's account can read it, and build the database:

```
chmod 600 .env
python manage.py migrate
python manage.py load_catalog
python manage.py collectstatic --noinput
python manage.py createsuperuser        # Master Gary's own account
```

Don't run `create_demo_data` on the live server.

## 6. Run the site (Gunicorn + Nginx)

Leave the `rlst` account (`exit`) so you're root again, and create the service:

```
nano /etc/systemd/system/rlst.service
```
```
[Unit]
Description=RLST LMS
After=network.target postgresql.service

[Service]
User=rlst
Group=www-data
WorkingDirectory=/home/rlst/rest_lms
ExecStart=/home/rlst/rest_lms/.venv/bin/gunicorn config.wsgi:application --workers 3 --bind unix:/run/rlst/gunicorn.sock --timeout 60
RuntimeDirectory=rlst
Restart=always

[Install]
WantedBy=multi-user.target
```
```
systemctl daemon-reload && systemctl enable --now rlst
systemctl status rlst        # should say "active (running)"
```

Then Nginx:

```
nano /etc/nginx/sites-available/rlst
```
```
server {
    listen 80;
    server_name lms.rlst.org;
    client_max_body_size 30M;          # uploads (thesis files up to 25 MB)

    location /static/ { alias /home/rlst/rest_lms/staticfiles/; }
    # No /media/ block on purpose: uploaded files are only served through the site, which checks who is asking.

    location / {
        proxy_pass http://unix:/run/rlst/gunicorn.sock;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```
```
ln -s /etc/nginx/sites-available/rlst /etc/nginx/sites-enabled/
rm -f /etc/nginx/sites-enabled/default
chmod 755 /home/rlst
nginx -t && systemctl reload nginx
certbot --nginx -d lms.rlst.org      # free HTTPS certificate; choose to redirect HTTP to HTTPS
```

Open `https://lms.rlst.org` and sign in. Once HTTPS works, add `DJANGO_HSTS_SECONDS=31536000` to `.env` and
`systemctl restart rlst` (browsers then refuse plain HTTP for a year, so only do this when HTTPS is solid).

## 7. Check email

Sign out and use **Forgot password?** with your own email. If nothing arrives in a few minutes (check spam), look at
`journalctl -u rlst -n 50` for an SMTP error and fix the `EMAIL_*` lines.

## 8. Nightly backups

As the `rlst` user, create `/home/rlst/backup.sh`:

```
#!/bin/sh
# Database + uploaded files, kept 30 days.
set -e
cd /home/rlst/backups
STAMP=$(date +%Y-%m-%d)
pg_dump --format=custom --dbname="postgres://rlst:choose-a-long-password@localhost:5432/rlst_lms" > db-$STAMP.dump
tar -czf media-$STAMP.tar.gz -C /home/rlst media
find /home/rlst/backups -type f -mtime +30 -delete
```
```
chmod 700 /home/rlst/backup.sh
```

**Copy the backups off the server** as well, so losing the server doesn't lose the records. Simplest: once a week on
your Mac run `scp -r rlst@lms.rlst.org:backups ~/RLST-backups/` and keep that folder on an encrypted disk
(FileVault on). Or use `rclone` to copy nightly to a cloud storage bucket the school owns.

**Restore test (do it once before the pilot):** on a test computer or second database,
```
createdb rlst_restore_test
pg_restore --dbname=rlst_restore_test db-2026-12-15.dump
```
and check the student count matches.

## 9. Daily jobs

As the `rlst` user, `crontab -e` and add:

```
# m  h  dom mon dow  command
30 1 * * * /home/rlst/backup.sh >> /home/rlst/backups/backup.log 2>&1
0  2 * * * cd /home/rlst/rest_lms && .venv/bin/python manage.py process_incompletes >> /home/rlst/jobs.log 2>&1
15 2 * * * cd /home/rlst/rest_lms && .venv/bin/python manage.py update_standing   >> /home/rlst/jobs.log 2>&1
```

Check `jobs.log` and `backups/` once a week.

## 10. Final checks

```
su - rlst
cd rest_lms && source .venv/bin/activate
python manage.py check --deploy
python manage.py pilot_check
```

Fix every FAIL. Then follow PILOT_TERM_RUNBOOK.md.

## Updating the site later

```
su - rlst
cd rest_lms && source .venv/bin/activate
/home/rlst/backup.sh                  # always back up first
git pull
pip install -r requirements.txt
python manage.py migrate
python manage.py collectstatic --noinput
exit
systemctl restart rlst
```

Update outside class times, and never on registration night.

## When the site is down

1. `systemctl status rlst nginx postgresql`: any not "active (running)"? `systemctl restart` it.
2. `journalctl -u rlst -n 100` shows the site's recent errors.
3. Disk full? `df -h`. Old backups are the usual cause: delete the oldest in `/home/rlst/backups`.
4. Still broken after an update: `git log --oneline -5`, then `git checkout PREVIOUS-COMMIT`, restart, and restore the
   database backup taken before the update if `migrate` changed it.

## Other ways to host it

A managed platform (Render, Railway, DigitalOcean App Platform, Heroku) can run Django with managed PostgreSQL, so there's
no server to update. If you go that way: start command `gunicorn config.wsgi:application`; set the same `.env` values
as environment variables in the platform's dashboard; and **attach a persistent disk** for `DJANGO_MEDIA_ROOT`, because
those platforms erase local files on every deploy (syllabi, student work, theses and issued transcripts live there).
Schedule the two daily jobs with the platform's cron feature. Check the platform's current docs and prices first.
