# Server setup: self-updating reports

The site generates its own reports on the EC2 host via a systemd timer
(`uptocure-refresh.timer`). Content lives **outside** the git checkout so the
`git reset --hard` deploy never touches it.

## One-time migration (run on the EC2 host)

```bash
# 1. Content directories, seeded from the repo copies
sudo mkdir -p /var/lib/uptocure
sudo cp -r /home/ubuntu/UpToCure/UpToCure/reports /var/lib/uptocure/reports
sudo mkdir -p /var/lib/uptocure/disease_requests
# Preserve any pending user requests
sudo cp /home/ubuntu/UpToCure/UpToCure/disease_requests/*.json /var/lib/uptocure/disease_requests/ 2>/dev/null || true
sudo chown -R ubuntu:ubuntu /var/lib/uptocure

# 2. Point the web app at the new content dir (drop-in for the gunicorn unit)
sudo systemctl edit uptocure
# add:
#   [Service]
#   Environment=UPTOCURE_REPORTS_DIR=/var/lib/uptocure/reports
#   Environment=UPTOCURE_REQUESTS_DIR=/var/lib/uptocure/disease_requests
sudo systemctl restart uptocure

# 3. Refresh job credentials + knobs
sudo mkdir -p /etc/uptocure
sudo cp /home/ubuntu/UpToCure/deploy/refresh.env.example /etc/uptocure/refresh.env
sudo chmod 600 /etc/uptocure/refresh.env
sudo vim /etc/uptocure/refresh.env   # set OPENAI_API_KEY

# 4. Generator dependencies
cd /home/ubuntu/UpToCure/reports_generator && pdm install --prod

# 5. Units (the deploy workflow re-installs these on every push to main)
sudo cp /home/ubuntu/UpToCure/deploy/uptocure-refresh.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now uptocure-refresh.timer
```

## Operating it

```bash
systemctl list-timers uptocure-refresh.timer      # next run
sudo systemctl start uptocure-refresh.service     # run now
journalctl -u uptocure-refresh -f                 # logs
curl -s localhost:8000/api/status | jq            # last run + month spend
cat /var/lib/uptocure/reports/.state/cost-ledger.json | jq '."'"$(date +%Y-%m)"'".total_usd'
```

The refresh job stops generating as soon as the month's ledger reaches
`MONTHLY_BUDGET_USD`. State (ledger, last run, accepted user requests) lives in
`/var/lib/uptocure/reports/.state/`.

## Report version history

Every regeneration and re-translation overwrites a report file, so the content
directory is its own git repository (started 2026-12-05). The refresh job
commits before each run (anything changed since the last one) and after it
(what it generated and translated). Rendered social cards (`.state/og-cache/`)
are left out. Set `UPTOCURE_VERSION_HISTORY=0` to turn it off.

```bash
cd /var/lib/uptocure/reports
git log --oneline | head                       # one commit per run
git log --stat -- "en/Pompe Disease.md"        # every version of one report
git diff HEAD~1 -- "fr/Pompe Disease.md"       # what the last run changed
```

It is backed up every morning at 06:30 to the private, versioned bucket
`s3://uptocure-report-history-100770781887/history/reports-history.bundle`
(eu-west-1) by `uptocure-history-backup.timer`. Each upload becomes a new S3
version. The server's IAM role, `uptocure-ec2-history-backup`, may only put
objects under `history/`. To restore, on any machine with AWS access:

```bash
aws s3 cp s3://uptocure-report-history-100770781887/history/reports-history.bundle .
git clone reports-history.bundle reports
```

## Backup (optional but recommended)

Content is no longer in git, so add a nightly backup, e.g. in `crontab -e`:

```
15 5 * * * tar czf /home/ubuntu/backups/uptocure-reports-$(date +\%u).tar.gz -C /var/lib/uptocure reports
```

(rotates over 7 days) or `aws s3 sync /var/lib/uptocure/reports s3://<bucket>/reports`.

## www redirect (done 2026-12-05)

`www.uptocure.com` redirects to `https://uptocure.com` with a single 301 that
keeps the path and query string. Certbot had placed the www server blocks in
`/etc/nginx/sites-available/default`; their `location /` (the nginx welcome
page) was replaced with `return 301 https://uptocure.com$request_uri;` and the
port-80 www redirect points at the same host. Backups of the previous files:
`/etc/nginx/backup-2026-12-05/`.

The `uptocure` site now also passes `X-Forwarded-Proto` and
`X-Forwarded-Host` to gunicorn, which the app's ProxyFix relies on.

The certificate (`certbot certificates`: uptocure.com + www.uptocure.com)
renews through `certbot.timer`. If certbot ever rewrites the www blocks, check:

```bash
curl -sI https://www.uptocure.com/ | grep -i location   # expect https://uptocure.com/
```
