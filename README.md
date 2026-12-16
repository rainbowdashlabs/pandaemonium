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
| `CARD_SYNC_HOURS` | `24` | How often cards and printings are imported from Scryfall; `0` switches it off |
| `TAG_SYNC_HOURS` | `168` | How often roles and mechanics are fetched from Scryfall's search; `0` switches it off |
| `IMAGE_SYNC_HOURS` | `24` | How often printings without an image embedding are added to the recognition index; `0` switches it off |
| `EMBEDDING_MODEL` | `Qdrant/Unicom-ViT-B-32` | fastembed image model of the recognition index; another model must also make 512-number vectors, and changing it rebuilds the index, during which scans find few cards |
| `RECOGNITION_MIN_MARGIN` | `0.05` | How far the best card must lead the second for a scan to count as certain |
| `JOB_CHECK_SECONDS` | `3600` | How often the server checks whether a card data job is due |
| `ADMIN_USERNAME`, `ADMIN_PASSWORD` | empty | Creates the first admin while no user exists; ignored afterwards |
| `FORWARDED_ALLOW_IPS` | `*` in the image | Proxies whose `X-Forwarded-*` headers are trusted; the login throttle counts per client address, so narrow it when the port is reachable without the proxy, and let the proxy replace any `X-Forwarded-For` the client sent (Traefik's default unless `forwardedHeaders.trustedIPs` is set) |

### Users

There is no sign-up. The first admin comes from `ADMIN_USERNAME` and `ADMIN_PASSWORD`, or from
`docker compose exec app python -m cli create-admin <name>`. Admins create further users and
admins on the user management page.

### Card data

Cards, printings and images come from Scryfall's bulk files, imported once a day; the roles and
mechanics (ramp, removal, tokens, …) come from one Scryfall search per tag, once a week, at the two
searches per second Scryfall allows, which takes about ten minutes. Admins can start both on the
card data page; the two never run at the same time. Cards legal in no format (playtest, tutorial
and joke cards) and cards without a paper printing (Arena-only cards) are left out. An import far
smaller than the data already there fails instead of deleting cards. Card images are loaded from
Scryfall, not stored.

### Card recognition

The camera image goes to the backend, which finds the card's edges (OpenCV), straightens it and
compares an image embedding of it with those of all printings (pgvector, HNSW). The recognition
index job downloads the small image of every printing once (about 100,000, roughly an hour on a
CPU the first time) and afterwards only adds new printings and printings whose image Scryfall
replaced. The model (about 0.5 GB) is downloaded from Hugging Face into `/data/models` when the
server starts.

The scan page streams camera frames over a WebSocket (`/api/scan`) and adds each card held steadily
in front of the camera to the collection; a card counts again only after it left the picture.
Browsers allow the camera only on HTTPS or on localhost, and the proxy must pass WebSocket upgrades
through (Traefik does by default).

To measure recognition on your own photos, put them into a folder, each named after the card it
shows (`Sol Ring.jpg`, `Sol Ring (2).jpg`), and run
`docker compose exec app python -m cli evaluate-recognition <folder>`. It prints the hit rate and
what each `RECOGNITION_MIN_MARGIN` would trade off.

### Volumes

- `/data`: Scryfall's bulk files (about 80 MB) and the recognition model (about 0.5 GB); both are
  downloaded again when missing.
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
