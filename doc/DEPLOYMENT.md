# Deployment

Requirements: Docker with Docker Compose, and a reverse proxy providing TLS.

## Development

```bash
cp .env.example .env
docker compose up --build
```

App: <http://localhost:5173>. API docs: <http://localhost:8000/api/docs>. Migrations run at startup.

## Production

```bash
cp .env.prod.example .env.prod      # fill in real values
docker compose -f docker-compose.prod.yml --env-file .env.prod build
docker compose -f docker-compose.prod.yml --env-file .env.prod up -d
docker compose -f docker-compose.prod.yml --env-file .env.prod exec backend alembic upgrade head
```

> **Production does not run migrations by itself.** Run `alembic upgrade head` after the first start and after every upgrade.

The app is published on port 6080. Restrict that port to your reverse proxy with a firewall rule.

### Behind a reverse proxy

- Forward the client address in `X-Forwarded-For`: rate limiting and the bank `Psu-Ip-Address` header use it.
- A first bank import can take minutes. The bundled nginx allows 300 s on the sync endpoint; check that proxies in front of it do not cut the request earlier.

## Upgrade

1. Back up the database.
2. `git pull`
3. Run the `build`, `up -d` and `alembic upgrade head` commands above.

Or run `./scripts/deploy.sh`, which does all of it: pull, build, database backup (`backups/pre_deploy_*.sql.gz`, not pruned by it), migrations, restart and health check. It uses `sudo` for Docker if your user cannot reach it.

## Backup and restore

`./scripts/backup.sh` writes a gzip dump to `backups/` and keeps 30 days. Example cron entry:

```
0 2 * * * /opt/moneto/scripts/backup.sh >> /var/log/moneto-backup.log 2>&1
```

Restore into an empty database:

```bash
gunzip -c backups/moneto_YYYYMMDD_HHMMSS.sql.gz | \
  docker compose -f docker-compose.prod.yml --env-file .env.prod exec -T db psql -U <user> <database>
```

A dump is useless for encrypted secrets without the same `TOTP_ENCRYPTION_KEY` (or `SECRET_KEY`): keep it with your backups, in a safe place.
