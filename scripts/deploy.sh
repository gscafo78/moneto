#!/bin/bash
# Deploy / aggiornamento in produzione
# Uso: ./scripts/deploy.sh
# Passi: pull, build, backup del database, migrazioni, riavvio, verifica.

set -euo pipefail

# Tutto dentro main: il git pull può riscrivere questo file mentre è in esecuzione.
main() {
    cd "$(dirname "${BASH_SOURCE[0]}")/.."

    [ -f .env.prod ] || { echo "Errore: manca .env.prod (vedi .env.prod.example)" >&2; exit 1; }

    echo "==> Pull ultime modifiche"
    git pull --ff-only origin main

    # sudo solo per Docker (se serve), così git resta con l'utente corrente
    local docker=(docker)
    docker info >/dev/null 2>&1 || docker=(sudo docker)
    local compose=("${docker[@]}" compose -f docker-compose.prod.yml --env-file .env.prod)

    echo "==> Build immagini"
    "${compose[@]}" build --pull

    echo "==> Backup database"
    "${compose[@]}" up -d --no-recreate --wait db
    local backup
    backup="backups/pre_deploy_$(date +%Y%m%d_%H%M%S).sql.gz"
    (
        umask 077
        mkdir -p backups
        "${compose[@]}" exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' | gzip > "$backup"
    )
    echo "    $backup"

    echo "==> Migrazioni database"
    "${compose[@]}" run --rm --no-deps -T backend alembic upgrade head

    echo "==> Riavvio servizi"
    "${compose[@]}" up -d --wait
    # nginx.conf è montato come file: va ricreato il container per rileggerlo
    "${compose[@]}" up -d --wait --no-deps --force-recreate nginx

    "${compose[@]}" ps
    echo "==> Deploy completato ✓"
}

main "$@"
exit
