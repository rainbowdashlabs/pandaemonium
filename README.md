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
| `CARD_LANGUAGES` | `en,de` | Languages whose printings are imported (English always): their images join the recognition index, so cards in those languages are recognised, and their printed names are searchable. More than English reads Scryfall's `all_cards` file (a few GB) instead of `default_cards`; the first image run after adding a language takes hours. Printings that exist only in a language not listed (some Japanese promos) are left out; printings without a scan of their own are not indexed. Removing a language removes its printings unless a collection names them |
| `TAG_SYNC_HOURS` | `168` | How often roles and mechanics are fetched from Scryfall's search; `0` switches it off |
| `IMAGE_SYNC_HOURS` | `24` | How often printings without an image embedding are added to the recognition index; `0` switches it off |
| `EMBEDDING_MODEL` | `Qdrant/Unicom-ViT-B-32` | fastembed image model of the recognition index; another model must also make 512-number vectors, and changing it rebuilds the index, during which scans find few cards |
| `RECOGNITION_MIN_MARGIN` | `0.05` | How far the best card must lead the second for a scan to count as certain |
| `OCR_ENABLED` | `true` | Read a card's name line (RapidOCR on the CPU: a text detector finds the line, a Latin recogniser reads it, umlauts included; the models, about 10 MB, are downloaded into `MODEL_DIR/rapidocr` once at start, and scanning works without OCR until they are ready) when the image alone is not enough: an uncertain match, or a printing with a twin in another language. A clearly read name decides the card and the printing's language |
| `OCR_MIN_SIMILARITY` | `0.75` | How closely the read name must match a card name (ignoring case, spaces, punctuation and umlauts) to decide |
| `OCR_STRONG_SIMILARITY` | `0.9` | From this similarity a read title decides the card even against a confident image match (a clearly read name is very likely right) |
| `COMBOS_ENABLED` | `true` | Show a deck's combos from Commander Spellbook in its analysis (the deck's card names are sent to commanderspellbook.com; answers are kept 24 h per card list, at most one request a second) |
| `CAPTURES_ENABLED` | `true` | Keep every scan decision (counted cards and review answers) with its straightened card image (JPEG, ~50 KB) and the camera picture around the card (~100 KB) under `DATA_DIR/captures`, with how sure the recognition was, so scans can be recognised again later without the cards. The collection's "Scans" page shows them and downloads the labelled ones as a ZIP named after their cards, ready for `evaluate-recognition`; "Alle Scans erneut erkennen" runs the current recognition over all kept images, lists the scans it now sees differently (apply rebooks the copy, or ignore) and the hit rate on cards picked by hand; admins can rescan all users' scans, each user then decides on their own |
| `RTC_ICE_SERVERS` | `[{"urls": "stun:stun.cloudflare.com:3478"}]` | ICE servers (as the browser's `RTCPeerConnection` takes them, JSON) with which a paired phone sends its live picture straight to the scan page; add a TURN server here for networks where phone and PC cannot reach each other directly. The STUN server sees both public IP addresses, never the picture |
| `TEXT_SYNC_HOURS` | `24` | How often cards whose rules text is new or changed are added to the builder's text index; `0` switches it off |
| `TEXT_EMBEDDING_MODEL` | `BAAI/bge-small-en-v1.5` | fastembed text model the builder compares rules texts with; another model must make 384-number vectors |
| `ANALYSIS_TARGETS` | built-in `config/analysis.toml` | Path to an own copy of the deck analysis targets |
| `JOB_CHECK_SECONDS` | `3600` | How often the server checks whether a card data job is due |
| `ADMIN_USERNAME`, `ADMIN_PASSWORD` | empty | Creates the first admin while no user exists; ignored afterwards |
| `FORWARDED_ALLOW_IPS` | `*` in the image | Proxies whose `X-Forwarded-*` headers are trusted; the login throttle counts per client address, so narrow it when the port is reachable without the proxy, and let the proxy replace any `X-Forwarded-For` the client sent (Traefik's default unless `forwardedHeaders.trustedIPs` is set) |

### Users

There is no sign-up. The first admin comes from `ADMIN_USERNAME` and `ADMIN_PASSWORD`, or from
`docker compose exec app python -m cli create-admin <name>`. Admins create further users and
admins on the user management page.

### Card data

Cards, printings and images come from Scryfall's bulk files, imported once a day; the roles and
mechanics (ramp, removal, tokens, …) come from one Scryfall search per tag, once a week, at one
search per second, which takes about ten minutes. Admins can start both on the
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

For steadier results, print a scan sheet (scan page → "Vorlage drucken", at 100 %): ArUco markers
locate the sheet and its card slots exactly, and its white, grey and black patches balance the
colours of every frame. The single sheet holds one card, the grid six (landscape); on the grid
each slot counts its own card, so six cards can be laid down, counted, and swapped for the next six. The scan page's
setup mode checks distance, tilt, sharpness, light and glare on an empty sheet before scanning.
Single sheets printed before the colour patches moved between the markers still work, but without
colour balance; print a new one.

Scans book cards without a printing by default, so reprints with the same artwork share one entry;
the scan page's "Druck merken" switch (remembered per browser) books the most similar printing
instead. Basic lands always keep their printing, to show which artworks one owns; since the whole
card's image barely tells their many printings apart, the image job also embeds the artwork (art
crop) of every English basic land printing, and a recognised basic land takes the printing whose
artwork looks most like the scanned one. A webcam cannot
tell foil reliably, so the "Foil" switch books scanned and picked cards as foil while it is on. In the
collection, "Drucke zusammenfassen" merges a card's entries at one location into one without a
printing (foil stays apart).

The scan page can scan into a deck instead of a location: each card goes onto the deck's main
board and to a location of the deck's own (made on first use, named after the deck). With "Aus dem
Fundus nehmen" (on by default) a copy already in the collection, outside every deck's location, is
moved there instead of adding a new one; undo puts it back.

Tokens (Treasure, Clue and the like) are imported as well, so they can be found, scanned and kept
in the collection; no format allows them, so decks, the builder, tags and suggestions leave them out.

Prices come with the card import from Scryfall's bulk data (EUR from Cardmarket's trend, USD from
TCGplayer, as of the last import). A card's price is its cheapest EUR printing; collection rows
use their printing's price (foil where foil), the collection shows its total value, a deck its
price and the price of the copies the collection does not hold, and the builder's buy list a sum.

A deck's analysis also lists its combos from Commander Spellbook (and the combos one more card
would complete) and the cards the user's own other decks often play together with its cards; other
users' decks are not used.
Printings in other languages take the prices of their English twin, which Scryfall prices instead.
After upgrading, prices appear with the next card import (start it under "Kartendaten" to have them
at once).

A phone can film instead of the computer's camera: "Handy koppeln" on the scan page shows a QR code
(valid 10 minutes) for `/handy/<token>`, which the phone opens without signing in. The phone only
sends frames for that user and sees slot outlines and counts; the scan page shows the recognised
cards, review list and undo, and sets where and how cards are booked. Each phone frame checks the
page's session. The pairing outlasts the page (opening the scan page again watches it again) and ends
when the phone page closes, when the page unpairs, or after the phone has been gone for 12 hours. Pairings are stored in the database and survive a
restart; their live connections are held in the backend process, so run one Uvicorn worker (the
image does). The scan page also works on a phone directly, behind HTTPS.

To measure recognition on your own photos, put them into a folder, each named after the card it
shows (`Sol Ring.jpg`, `Sol Ring (2).jpg`), and run
`docker compose exec app python -m cli evaluate-recognition <folder>`. It prints the hit rate and
what each `RECOGNITION_MIN_MARGIN` would trade off; `--ocr` reads the name line and the collector line as the app does, and photos may be named after a card's German name too. `--long-side 1920` first scales full-size photos down to what the scan page's camera sends.

`python -m cli evaluate-captures --ocr` measures the same on the kept scan images instead: per
outcome (counted, picked in a review) how often the image search, the read name line, and both
together lead to the card the scan was labelled with, and which names were misread. `--user` and
`--limit` narrow it down. `--surround` takes the camera picture each scan keeps around its card
(newer scans only) and finds and cuts out the card again, so changes to cutting out are measured
too.

### Checking a deck

"Deck prüfen" on a deck's page checks the physical deck against its list: the scan page (or a
paired phone) scans the cards one by one, and each card it counts ticks a copy on the list instead
of booking it; picks in the review list tick too. Commander and main board count, the sideboard
when chosen, the maybe board never. A check is saved, so it can be paused and taken up again. Its
result lists what is missing, what is too many and what was ticked; a missing card can be taken off
the list (its copy at the deck's location goes to no location), a card too many put into the deck
from the stock, and a difference accepted as it is. The deck's page keeps the checks with their
outcome.

### Deck analysis

The analysis checks a deck against targets kept in `backend/src/config/analysis.toml`:

- the land count after Frank Karsten (base + per mana value × average mana value of the spells −
  per cheap card × ramp and draw spells of mana value 2 or less, separately for commander and
  60-card decks);
- coloured sources per colour after Karsten's 2022 table for 60-card decks, by the pips of the
  most demanding spell and the turn its mana value puts it on; commander decks multiply those
  values by 1.6, a common approximation of his 99-card table, not its exact numbers. Lands that
  fetch others count for what they can find; hybrid symbols count for each of their colours,
  Phyrexian symbols for none;
- the number of cards per role (ramp, draw, removal, board wipes; any tag can be added);
- the share of spells that fit the deck's mechanics;
- how the collection covers the deck.

To change the targets, copy the file, mount it into the container and point `ANALYSIS_TARGETS` at
it; a copy that lacks a key stops the server at start.

### Deck builder

The builder fills a deck up to its format's size from free copies in the user's collection (owned
minus what the user's decks play outside the maybe board): first the roles up to the analysis
targets, then the cards that best fit the deck's mechanics (derived from the commander's or the
deck's tags when none are set), share keywords with them, play like them (by an embedding of the
rules text) and are popular (EDHREC rank), with at most a tenth of the spells at mana value 6 or
more; then lands up to Frank Karsten's count for the resulting curve, own non-basic lands
(including fetch lands) first, the rest basic lands by the colours' mana symbols. 60-card decks
take copies up to a card's limit (one for restricted cards), also of cards already in the deck.
Nothing changes until the proposal is applied, and cards left out stay out of the next proposal.
An optional buy list names cards without free copies that would fit.

### Volumes

- `/data`: Scryfall's bulk files (about 80 MB), the recognition model (about 0.5 GB) and the
  builder's text model (about 70 MB); all are downloaded again when missing.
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
