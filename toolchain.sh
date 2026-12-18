#!/usr/bin/env bash
#
# Common build and verification commands for this repository.
#
# Every command runs from the repository root's sub-directories regardless of the caller's working
# directory, and inside the project's nix environment via `direnv exec`.
#
# Usage: ./toolchain.sh <command> [args...]
#        ./toolchain.sh help

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FRONTEND="$ROOT/frontend"
BACKEND="$ROOT/backend"
PORT_BACKEND="${PORT_BACKEND:-8000}"
DEV_COMPOSE=(docker compose -f "$ROOT/compose.dev.yml")
DB_CONTAINER=pandaemonium-dev-db

run() {
    if [ -f "$ROOT/.envrc" ] && command -v direnv >/dev/null 2>&1; then
        if ! direnv exec "$ROOT" true >/dev/null 2>&1; then
            echo "The nix environment is not allowed yet. Allow it once with:" >&2
            echo "    direnv allow $ROOT" >&2
            exit 2
        fi
        direnv exec "$ROOT" "$@"
    else
        "$@"
    fi
}

usage() {
    cat <<'USAGE'
Usage: ./toolchain.sh <command> [args...]

Database
  db-up                 Start the development Postgres with pgvector on localhost:5433, without
                        a compose network
  db-down               Stop it again (the data stays in its volume)
  db-reset              Stop it and delete its volume

Frontend
  fe-build              Type-check with vue-tsc, then build
  fe-typecheck          vue-tsc only
  fe-dev                Vite dev server, proxying /api to the backend
  fe-install            npm install
  fe-test               Unit tests with vitest
  fe-deploy             Build and copy the result to backend/static, so the backend serves the
                        whole app from one port as the image does

Backend
  be-test [args]        All tests (needs db-up)
  be-test1 <pattern>    One module or test, e.g. `be-test1 test_static`
  be-dev                uvicorn with --reload on port 8000 (PORT_BACKEND overrides)
  be-serve              fe-deploy, then serve everything
  be-lock               Regenerate Pipfile.lock

Docker
  docker-build [args]   Build the production image
  docker-app            Start it with its database, detached, on port 8080
  docker-app-down       Stop it again
  docker-dev            Start the dev stack: database, backend with --reload, Vite on 5177;
                        its database also uses port 5433, so run db-down first

Combined
  verify                be-test, fe-test and fe-build, what CI runs
USAGE
}

fe() { cd "$FRONTEND"; }
be() { cd "$BACKEND/src"; }

cmd="${1:-help}"
shift || true

case "$cmd" in
    db-up)
        if ! docker container inspect "$DB_CONTAINER" >/dev/null 2>&1; then
            docker run -d --name "$DB_CONTAINER" -p 127.0.0.1:5433:5432 \
                -e POSTGRES_USER=pandaemonium -e POSTGRES_PASSWORD=pandaemonium -e POSTGRES_DB=pandaemonium \
                -v pandaemonium-dev-db:/var/lib/postgresql/data \
                -v "$ROOT/docker/create-test-database.sql:/docker-entrypoint-initdb.d/create-test-database.sql:ro" \
                pgvector/pgvector:pg17 >/dev/null
        else
            docker start "$DB_CONTAINER" >/dev/null
        fi
        until docker exec "$DB_CONTAINER" psql -U pandaemonium -d pandaemonium_test -c "SELECT 1" >/dev/null 2>&1; do sleep 1; done
        echo "Postgres is up on localhost:5433"
        ;;
    db-down)       docker stop "$DB_CONTAINER" >/dev/null ;;
    db-reset)      docker rm -f "$DB_CONTAINER" >/dev/null; docker volume rm -f pandaemonium-dev-db >/dev/null ;;

    fe-build)      fe; run npm run build "$@" ;;
    fe-typecheck)  fe; run npx vue-tsc -b "$@" ;;
    fe-dev)        fe; run npm run dev -- "$@" ;;
    fe-install)    fe; run npm install "$@" ;;
    fe-test)       fe; run npm test -- "$@" ;;
    fe-deploy)
        fe; run npm run build
        rm -rf "$BACKEND/static"
        cp -r "$FRONTEND/dist" "$BACKEND/static"
        echo "backend/static updated"
        ;;

    be-test)       be; run python -m unittest discover -s tests -t . "$@" ;;
    be-test1)
        [ $# -ge 1 ] || { echo "be-test1 needs a module or test, e.g. test_static" >&2; exit 2; }
        pattern="$1"; shift
        be; run python -m unittest "tests.$pattern" -v "$@"
        ;;
    be-dev)        be; run uvicorn main:app --reload --port "$PORT_BACKEND" "$@" ;;
    be-serve)
        "$ROOT/toolchain.sh" fe-deploy
        be; run uvicorn main:app --port "$PORT_BACKEND" "$@"
        ;;
    be-lock)       cd "$BACKEND"; run pipenv lock "$@" ;;

    docker-build)     cd "$ROOT"; docker build -t pandaemonium:dev . "$@" ;;
    docker-app)       cd "$ROOT"; docker compose up -d --build "$@" ;;
    docker-app-down)  cd "$ROOT"; docker compose down "$@" ;;
    docker-dev)       "${DEV_COMPOSE[@]}" up --build "$@" ;;

    verify)
        "$ROOT/toolchain.sh" be-test
        "$ROOT/toolchain.sh" fe-test
        "$ROOT/toolchain.sh" fe-build
        ;;

    help|-h|--help) usage ;;
    *) echo "Unknown command: $cmd" >&2; echo >&2; usage >&2; exit 2 ;;
esac
