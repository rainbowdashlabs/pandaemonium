# Pandaemonium

Scan your Magic: The Gathering cards with a webcam and build decks from the cards you own.

## Running it

The image `ghcr.io/rainbowdashlabs/pandaemonium` holds the backend and the built frontend. It needs a
Postgres database with the [pgvector](https://github.com/pgvector/pgvector) extension, for example
`pgvector/pgvector:pg17`. The schema is migrated on every start.

- `compose.yml` runs the app with its database locally on port 8080.
- `compose.prod.yml` is a template for a server behind Traefik (`PANDAEMONIUM_HOST`, `POSTGRES_PASSWORD`).

### Environment

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | `postgresql+psycopg://pandaemonium:pandaemonium@localhost:5433/pandaemonium` | Database connection |
| `DATA_DIR` | `/data` in the image | Downloaded card data and model files |
| `CORS_ORIGINS` | empty | Comma-separated origins allowed to call the API from elsewhere |
| `LOG_FORMAT` | `json` in the image | `json` writes ECS JSON lines to stdout |
| `ADMIN_USERNAME`, `ADMIN_PASSWORD` | empty | Creates the first admin while no user exists; ignored afterwards |
| `FORWARDED_ALLOW_IPS` | `*` in the image | Proxies whose `X-Forwarded-*` headers are trusted; the login throttle counts per client address, so narrow it when the port is reachable without the proxy, and let the proxy replace any `X-Forwarded-For` the client sent (Traefik's default unless `forwardedHeaders.trustedIPs` is set) |

### Users

There is no sign-up. The first admin comes from `ADMIN_USERNAME` and `ADMIN_PASSWORD`, or from
`docker compose exec app python -m cli create-admin <name>`. Admins create further users and
admins on the user management page.

### Volumes

- `/data`: card data downloads and model files; can be rebuilt but takes time.
- The database volume holds users, collections and decks.

## Development

`./toolchain.sh help` lists every command. The usual loop:

```sh
direnv allow
./toolchain.sh db-up        # Postgres with pgvector on localhost:5433
./toolchain.sh fe-install
./toolchain.sh be-dev       # backend on :8000
./toolchain.sh fe-dev       # Vite, proxying /api to the backend
./toolchain.sh verify       # what CI runs
```

## Attribution

Card data and images come from [Scryfall](https://scryfall.com). Pandaemonium is unofficial Fan Content
permitted under the Fan Content Policy. Not approved/endorsed by Wizards. Portions of the materials
used are property of Wizards of the Coast. ©Wizards of the Coast LLC.

## License

AGPL-3.0-or-later
