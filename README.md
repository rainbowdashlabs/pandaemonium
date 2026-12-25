# Pandaemonium

Scan your Magic: The Gathering cards with a webcam and build decks from the cards you own.

## Running it

The image `ghcr.io/rainbowdashlabs/pandaemonium` holds the backend and the built frontend. It needs a
Postgres database with the [pgvector](https://github.com/pgvector/pgvector) extension, for example
`pgvector/pgvector:pg17`. The schema is migrated on every start.

- `compose.yml` runs the app with its database locally on port 8080.
- `compose.prod.yml` is a template for a server behind Traefik on the external network `traefik`, with its own
  pgvector database. It reads `PANDAEMONIUM_HOST` and `POSTGRES_PASSWORD` (optionally `TRAEFIK_CERT_RESOLVER`) from
  a `.env` beside it, and Watchtower updates the app when a new `latest` image appears. Create the first admin with
  `docker exec -it -w /app/src pandaemonium python -m cli create-admin <name>`.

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

### Card feeder

`hardware/card-feeder/` holds a 3D-printed card feeder for the scan page. A stack of cards goes
into the shaft. Each press of the lever moves the bottom card into the field and the card from the
field over an edge into the drawer. A phone lying on top of the light hood is the camera.

The feeder's deck carries the app's `feeder` scan template: markers 20–23 and colour patches, at
the height where the cards lie. The scan page finds it like a printed sheet; it is not on the print
page. Everything is built from parameters by `build_feeder.py`, a Blender script:
`blender -b -P hardware/card-feeder/build_feeder.py` rebuilds the parts and writes the print files
to `hardware/card-feeder/print/`. The deck's geometry comes from `sheet.json`, which
`python -m cli feeder-sheet` (in `backend/src`) prints from the template, and a test keeps the two
equal.

**Printing** (Bambu P2S with AMS, 0.2 mm layers; every file is already in its printing position):

| File | Filament | Count | Note |
|---|---|---|---|
| `base.3mf` | grey, white, black PLA or PETG | 1 | deck on a textured plate (a smooth plate makes it glossy) |
| `hood.3mf` | white PETG, translucent PETG (lips) | 1 | top plate on the bed |
| `lever.stl` | PETG | 1 | arm needs support |
| `pinion_feed.stl`, `pinion_field.stl`, `freewheel_feed.stl`, `freewheel_field.stl` | PETG | 1 each | the pawls must flex: no PLA |
| `hub_feed.stl`, `hub_field.stl` | PLA or PETG | 2 each | |
| `brake_field.stl` | TPU 95A | 1 | |
| `shaft.stl`, `bracket.stl`, `drawer.stl`, `spacer_field.stl`, `spacer_pivot.stl` | PLA or PETG | 1 each | |
| `back_plate_unsleeved.stl` | PLA or PETG | 1 | stands as a thin wall: brim recommended |
| `gate_unsleeved.stl`, `guide_unsleeved_*.stl` | PLA or PETG | 1 set | cards without sleeves (with the back plate) |
| `gate_sleeved.stl`, `guide_sleeved_*.stl` | PLA or PETG | 1 set | cards in sleeves |
| `insert_pixel7.stl` | PLA or PETG | 1 | phone insert |

Bambu Studio loads each 3MF as one object with its parts, but without their filaments: assign
them per part. `base` is the grey body, `base_2` the white inlays, `base_3` the black ones; `hood`
is the white body and `hood_2` the translucent lips.

**Bought parts:**
- 6 × 623ZZ bearings;
- 6 × O-ring 18 × 2.5 mm, NBR 70 Shore A, as the wheels' tyres (two on each feed hub, one on each field hub). `O_RING` in `build_feeder.py` sets the size; the build refuses a ring that would stretch less than 2 % or more than 7 % on its groove. The hubs print lying without support;
- M3 threaded rod: 142 mm (feed axle) and 168 mm (field axle);
- M3 screws:
  - 1 × M3×22 for the lever's pivot;
  - 3 × M3×10 and 4 × M3×18 with low heads (DIN 7984) for the bracket and the hood's posts;
- M3 nuts: about 20 plain ones and 3 with a nylon insert (DIN 985);
- 2 dowel pins, 3 × 5 mm (or pieces of 3 mm rod), for the phone insert;
- a rubber band of about 40 mm;
- a USB COB LED strip: 5 V, 4000 K, CRI ≥ 90, 8 mm wide, with an inline dimmer. About 56 cm of it go around the hood.

**Assembly:**
- **Base:** the nuts drop into slots from the base's open bottom. Where two screws share a slot, put in the upper nut first, then hold the lower one at its hole (on a screwdriver tip) while starting its screw.
- **Bearings:** press them into the blocks and the front bosses.
- **Feed axle (W1):**
  - feed hubs with two O-rings each, each hub locked between two nuts;
  - inside the drum on the front: the freewheel hub with its nylon insert nut;
  - then the feed pinion, held by a nut.
- **Field axle (W2):**
  - field hubs with one O-ring each;
  - in front of the boss: the TPU brake washer, pressed on by a nylon insert nut. Tighten it just until the wheel no longer turns back while the lever returns; more only makes the lever heavier;
  - then the spacer, the field pinion and its freewheel hub with a nylon insert nut.
- **Bracket and lever:**
  - screw the bracket to the front wall;
  - fit the lever:
    1. press its two bearings in, with the spacer between them;
    2. turn the feed pinion so that the locking saddle in its drum points down and to the right (half past four, seen from the front). In any other position the lever's locking arc jams against the drum at the end of a press;
    3. slide the lever, at rest, onto the pivot screw;
  - hook the rubber band between the lever's hook and the bracket's anchor.
- **Hood:**
  - glue the LED strip to the hood walls' inner faces behind the lips, LEDs facing inward. The cable leaves through the notch in the back wall next to the right post;
  - screw the posts to the base's back wall.
- **Phone:** lay the insert on the hood with the dowels and put the phone in it screen up, camera end towards the lever. The charging cable plugs in through the opening at the insert's back end.
- **Cables:** press the LED cable (outer column) and the charging cable (inner column) into the clips on the back of the right post, down to the table. The clips' slots are 3.4 mm wide; a thinner LED lead is held by looping it once around the post between two clips.

**Use:**
- Cards without sleeves take the `unsleeved` gate, guides and back plate. Cards in sleeves take the `sleeved` gate and guides, without the back plate.
- Each press moves the next card into the field; the scan page picks it up as from a printed sheet.
- The shaft's outer long side has a window down to a recess in the base, to take the stack out again; the drawer runs on guide ribs and has a slot in its front to reach the cards.
- The drums hang 0.8 mm above the table, so the feeder needs a flat surface.

**Another phone:** measure it and set `PHONE` in `build_feeder.py`:
- length and width;
- the lens centre from the camera end and from the left edge, seen from the back with the camera end up;
- the camera bar's position and depth;
- the lens window's diameter.

Then build again. `insert_pins` stops the build if the dowels do not fit the phone.

**To watch in the first print:**
- the feed drum's wall at the locking saddle (0.8 mm outside the ratchet's valleys);
- whether the pawls click reliably;
- whether the next card stays in the shaft. The tuning figure for that is `FEED_SECTOR_TEETH`.

### Card sorter

`hardware/card-sorter/` holds an automatic version of the card feeder. It feeds a stack card by
card, the scan page recognises each card, and a tilt board and a bin sled drop it into one of six
bins. It uses the feeder's deck, shaft, gates, guides, wheels, hood and phone insert unchanged, on a
frame of 2020 aluminium profiles:
- a stepper motor on each wheel axle in place of the lever;
- under the drop edge, a tilt board that a servo tips to the back or the front;
- below it, a sled with two rows of three bins that a third stepper moves sideways.

`blender -b -P hardware/card-sorter/build_sorter.py` builds the machine from the feeder's build
script plus its own parts and writes the print files to `hardware/card-sorter/print/`. It also lists how many screws, nuts, T-nuts and bearings the model holds, to compare with the bought parts below.

**Printing** (0.2 mm layers; every file is already in its printing position):

| File | Filament | Count | Note |
|---|---|---|---|
| `base.3mf`, `hood.3mf`, `shaft.stl`, `back_plate_unsleeved.stl`, gates and guides, `insert_pixel7.stl` | as for the feeder | as for the feeder | the base has no drawer rails |
| `hub_feed.stl`, `hub_field.stl` | PLA or PETG | 2 each | |
| `cradle_left.stl`, `cradle_right.stl` | PETG | 1 each | the right one stands about 185 mm tall: use a brim; its lower corner hook is an 8 mm overhang |
| `motor_mount.stl` | PETG | 1 | |
| `tilt_board.stl`, `tilt_bracket.stl`, `tilt_stop.stl` | PETG | 1 each | the stop is glued into the board's seat |
| `sled.stl` | PLA or PETG | 1 | 224 × 220 mm |
| `sled_clamp.stl` | PETG | 4 | |
| `sled_belt_clamp.stl`, `sled_belt_strip.stl` | PETG | 1 each | |
| `bin.stl` | PLA | 6 | |
| `rod_holder_switch.stl`, `rod_holder_left.stl`, `rod_holder_right.stl` | PETG | 1 each | block with a blind seat for the rod, closed by a cap outside the foot, and a flat tab for one M5 screw; prints as exported, the seat's arch may need a little support |
| `rod_holder_through.stl` | PETG | 1 | the back holder of the right foot: a through seat, closed by the electronics box's wall; same tab |
| `idler_holder_back.stl`, `idler_holder_front.stl` | PETG | 1 each | snap into the foot's top slot; print upside down as exported |
| `sled_motor_mount.stl` | PETG | 1 | |
| `corner_bracket.stl` | PETG | 4 | |
| `rail_plate.stl`, `joint_plate.stl` | PETG | 4 each | |
| `electronics_box.stl`, `electronics_box_lid.stl` | PLA or PETG | 1 each | |
| `cable_clip.stl` | PETG | 15 | snaps into a profile's 5 mm slot; print one first and press it into a profile before printing the rest (widen `CLIP["slit"]` to 2.0 if it jams) |

**Bought parts:**
- **Frame:** 2020 profiles with a 5 mm slot (type I, "slot 5"):
  - 2 × 264 mm feet;
  - 4 × 159 mm posts;
  - 2 × 390 mm rails;
  - 2 × 264 mm beams.
- **Frame fasteners:** 34 × M5 × 10 pan-head screws, 2 × M5 × 10 countersunk (DIN 7991, for the sled motor mount, so their heads stay clear of the motor screws) and 2 × M5 × 8 pan-head screws (through the electronics box's 2.4 mm wall; a longer screw would reach the slot's floor), with 38 M5 T-nuts for the 5 mm slot, plus a few of each in reserve. The 4 and 5 mm thick plates leave 3 to 4 mm of thread in the T-nut, which is all its thickness takes, so a longer screw gains nothing. M5 × 8 is too short for them.
- **Motors:** 2 × NEMA 17 pancake motors, 42 × 42 × 23.5 mm with a 21 mm shaft, for the wheels; 1 × NEMA 17, 42 × 42 × 38 mm with a 24 mm shaft, for the sled; 2 flexible couplers 5 → 3 mm; 1 servo MG90S or MF90 with its horns and screws.
- **Sled:**
  - 2 × 8 mm rods, 430 mm long (the holders' closed ends stand 432 mm apart, 1 mm of play on each side);
  - 4 × LM8UU linear bearings;
  - a GT2 belt 6 mm wide, about 950 mm, a 20-tooth GT2 pulley for 5 mm and a smooth GT2 idler for 3 mm on an M3 × 40 screw.
- **Switch:** a microswitch with lever (20 × 6.5 × 10 mm) as the sled's home switch, with 2 × M2 × 10 screws.
- **Light:** a 5 mm warm white LED as the gloss light.
- **From the feeder's list:** the feed and field wheels' bearings, nuts, O-rings and dowels, and the LED strip.
- **M3 threaded rod:** 150.5 mm for the feed axle, 167.5 mm for the field axle.
- **M3 screws:**
  - 3 × M3 × 10 with low heads (DIN 7984) for the motor mount on the base, with their nuts in the base;
  - 4 × M3 × 10 with low heads for the hood's posts;
  - 12 × M3 × 8 for the three motors;
  - countersunk (DIN 7991) with nuts for the sled: 8 × M3 × 16 for the clamps and 2 × M3 × 12 for the belt clamp and its strip;
  - 1 × M3 × 12 as the tilt board's pin;
  - 4 × M3 × 8 for the box lid, cut into the posts' 2.5 mm holes.
- **Small screws:** 4 × M2 × 6 self-tapping (2 for the servo horn on the board's flange, 2 for the servo's tabs; the servo's pack carries them), 4 × M2.5 × 6 for the perfboard on its standoffs.
- **Electronics:** see "Electronics and firmware" below.

**Assembly:**
- **Frame:**
  - posts on the feet, with a joint plate on the outer end face of each;
  - rails between the posts at the top, with a rail plate on the outer face across each rail end and its post; build the left end (foot, posts, joint plates) with the rails first and the right end last, so the rods can be fitted between them (see "Sled");
  - beams across the rails, with a corner bracket on each beam's outer side.
  - Everything sits on outer faces, so nothing reaches into the bins' way out.
- **Base:** stand it on the beams. Screw the left cradle into the left beam's outer slot and the right cradle onto the right beam's top slot, so their corner hooks hold the base.
- **Feed drive:**
  - the wheels on the threaded rods as on the feeder;
  - the motor mount on the base's front wall, with the bracket's three screws;
  - the couplers, then the motors from the front.
- **Tilt board:** assemble the board, its pin screw and the bracket off the machine, then screw the bracket under the right beam. Once it is in place, the pin screw is out of reach. Cut each arm of the double-armed horn to 10.75 mm from the hub's centre (21.5 mm overall) with side cutters and screw it to the board's flange on the bench, with two M2 × 6 screws from the horn side; use the flange's two holes as a drill guide for 1.5 mm pilot holes in the horn where its own holes do not line up. Then screw the servo into its cradle and push the horn onto the shaft along the board's pivot line; the shaft's tip stands out of the horn into the flange's pocket, and the spline holds the board.
- **Sled:**
  - rod holders on the feet, the one with the switch at the back left, each screwed to the foot's top slot with one M5 screw through its tab: fit the left ones first and push each rod into its left holder's blind seat; then bring the right end of the frame onto the rails and the rods, so the rod at the front slides into the right holder's seat and the rod at the back into the through seat, which the electronics box closes when it is screwed on; each rod then sits between two closed ends and cannot walk (1 mm of play on each side; at the back of the right foot the rod ends against the box's wall);
  - rods through the clamps with their bearings;
  - clamps under the sled plate, each bearing between the clamp's end walls, with countersunk screws from the pockets and nuts in the clamps' undersides;
  - the idler between its holders on the left foot, which snap into the slot;
  - the sled motor on its mount outside the right foot;
  - the belt around pulley and idler, its two ends laid teeth up into the belt clamp's groove and pressed in by the strip below it.
- **Bins:** they sit in the sled's pockets. In every sled position each one comes out to the front or the back when lifted over its pocket's edge, and the slot in its outer wall reaches under the stack.
- **Electronics box:** it stands on the table against the right foot's outer face, behind the sled motor, screwed into the foot's slot. The ESP32 sits flat on the perfboard, on low headers or soldered directly, with its USB-C socket under the opening in the box's top. The DC jack is in the wall facing the back.
- **Cables:** they run in clips to the box:
  - the feed motors along the front rail and the right beam;
  - the servo and the gloss LED along the right beam;
  - the home switch up the left back post;
  - everything else along the back rail, then down the right back post.
  - Before the lid goes on, lay the cables into the notches in the top.

**Before the first print:** print one cable clip and one idler holder and press them into a piece of profile: the barb has to snap in behind the slot's lips and hold. Test the drop with cardboard. Hold a plate at 30° over a box 100 mm deep and check that a card in a sleeve slides off it into the box without wedging against the far wall.

**How a card lands:**
- Two guide fins in the output bay, part of the base, on both sides of the drop, keep a falling card straight.
- A stop across the far end of the tilt board keeps it from sliding beyond. The stop is printed on its own (`tilt_stop.stl`) and glued into its seat on the board.
- Shallow grooves across the board in the tipping direction let it glide off sideways but keep it from turning as it lands.
- While the card tips over the edge, between 30 and 46 mm of the stroke, both wheels run slowly. The card tips instead of being thrown.

#### Electronics and firmware

The sorter is driven by an ESP32-S3 DevKitC with three TMC2209 drivers on a perfboard in the
electronics box. Parts:
- ESP32-S3 DevKitC-1 (N8 or N16R8);
- 3 × TMC2209 modules;
- a 12 V / 3 A power supply with a 5.5 × 2.1 mm panel jack, and a 5 V / 3 A buck converter for the ESP32 and the servo;
- an NPN transistor with resistors for the gloss LED, and optionally a logic-level MOSFET for the hood's LED strip;
- a 100 × 70 mm perfboard, headers and cables.

| Signal | GPIO | Goes to |
|---|---|---|
| Feed wheel STEP / DIR | 4 / 5 | TMC2209 at UART address 0 |
| Field wheel STEP / DIR | 6 / 7 | TMC2209 at UART address 1 |
| Sled STEP / DIR | 15 / 16 | TMC2209 at UART address 2 |
| Drivers EN (all three) | 17 | low enables |
| Drivers UART TX / RX | 18 / 8 | PDN_UART of all three, TX through 1 kΩ |
| Tilt servo | 9 | MG90S signal, servo on 5 V |
| Home switch | 10 | to GND, normally open |
| Gloss LED | 11 | transistor base |
| Hood light | 12 | MOSFET gate (PWM) |

Each TMC2209's address is set with MS1/MS2: 0 = both low, 1 = MS1 high, 2 = MS2 high.

**Flashing:** `hardware/card-sorter/firmware` is a PlatformIO project. Run `pio run -t upload` with the
ESP32 on its USB port marked USB.

**Setting up:**
1. Without stored WLAN, the sorter opens the access point `Pandaemonium-Sorter-XXXX`.
2. Its page takes the WLAN, the server address (for example `wss://cards.example.org`) and the
   pairing code that Pandaemonium shows under "Sortierer koppeln".
3. The sorter then trades the code for its own token and keeps it.
4. Holding the BOOT button for three seconds forgets everything and opens the access point again.

A `wss://` server must have a Let's Encrypt certificate; `ws://` is accepted for a server on the local network.

**Testing without a server:** the same commands as from the server arrive as JSON lines on the USB
serial port (115200 baud), for example:
- `{"seq":1,"type":"home"}`;
- `{"seq":2,"type":"route","row":0,"column":1}`;
- `{"seq":3,"type":"feed"}`;
- `{"seq":4,"type":"jog","axis":"field","mm":5}`;
- `{"seq":5,"type":"calibrate","feedStroke":69.9}`.

The calibration is kept in the ESP32's flash.

**Rows and columns:** `route` takes a `row` (0 the back row, 1 the front row) and a `column` (0 the
column farthest from the home switch at the left, 2 the nearest). Bin `row × 3 + column` in
Pandaemonium is that bin. The sled stays within 165 mm of the switch; `calibrate` refuses columns
beyond that, a handover longer than the stroke, and tilts that would leave the servo's range.

#### Sorting

1. **Pair:** under "Sortierer", "Sortierer koppeln" shows a code for the sorter's setup page. Once
   paired, the sorter appears there with whether it is connected. The same page renames and
   removes it, runs the homing, feeds one card, tilts, drives to each bin and jogs the axes, switches
   the lights, and reads and saves the calibration.
2. **Plan the bins:** under "Sortierer → Fachpläne", a plan defines the six bins.
   - Bin 1 takes every card the scan is unsure of or could not book (none left in stock, refused by
     the deck); bin 6 every card no rule took.
   - Bins 2 to 5 are tried in order. Each holds rules, any of which may match, and each rule
     holds conditions that must all hold: a running deck check needing the card (which also ticks
     it there), a deck, a location the card already lies at, more than N copies, colours, a type
     word, rarity, set, mana value, price and foil.
   - A bin with a location moves the copy of a card counted into the collection there. Cards booked
     into a deck or a deck check stay as the scan booked them.
   - Without a plan, unsure cards go to bin 1 and everything else to bin 6.
3. **Sort:** open the scan page with the camera (or the phone) on the sorter's field and press
   "Sortieren starten". The sorter homes, feeds a card, waits for the scan to book it, drives the
   sled and tilts the card into its bin, and feeds the next. Cards are booked by the scan page's
   target and switches (location, deck or deck check, foil), as when scanning by hand.
   - The panel shows how many cards each bin got and the card sorted last.
   - Pause takes effect after the card in hand; Stop halts the session and the sorter at once. The
     session pauses by itself when a card is not recognised, no frames arrive, or every booking
     would fail alike (a finished deck check, a deleted target), and ends when the stack is empty,
     on a sorter error or when the sorter is gone. The panel shows the reason.
   - Undo takes the last card's copy out of the collection and its tick off a deck check; the card
     itself stays in its bin. Cards booked into a deck are taken back on the deck page.
4. **Review bin:** cards in bin 1 are on the scan page's review list with their picture. Picking
   the right card books it; while a plan is running, the page shows which bin it belongs in and
   books it to that bin's location.

**Foils:** a card whose printing exists only as foil or only as non-foil is booked as such. For any
other, the star (★) or dot (•) of its collector line decides, and else a second picture under the
gloss LED: foil shows changing colours where plain card shows a white sheen. When none of these is sure,
the card stays booked as the scan's foil switch set it, and its scan is marked as unsure.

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
