# Build and publish: live 3D map of Braga's buses

Instructions for Claude Code on Luís's server. Build this app **from scratch** from this document, test it, then
publish it at **https://tub.singleuseapps.com**. There is no existing code to copy. This file is complete on its own.

A working version was built and tested before this was written. The data formats, traps, formulas and numbers
below come from that work, so follow them even where a simpler approach looks good enough.

**Contents:** 1 Goal · 2 Ground rules · 3 Architecture · 4 Data sources · 5 Traps in the data · 6 Backend · 7 Route
shapes · 8 Movement between GPS readings · 9 API · 10 Frontend · 11 Map · 12 3D buses · 13 Camera · 14 Panels and
text · 15 Look · 16 Tests · 17 Build order · 18 Publish · 19 Operate · Appendix A: map style · Appendix B: 3D bus layer

---

## 1. Goal

A public website, in European Portuguese, where anyone in Braga can:

1. See every TUB bus moving live on a 3D map.
2. Search for a stop and see how many minutes until each bus arrives, and how late it is.
3. Tap a bus and ride along with it, with its next stops and times.
4. Open a line and see its route, stops and buses.
5. Find the stops nearest to them, and save favourite stops.

It must work well on phones, load without installing anything, and use the same few requests to TUB whether it has
one visitor or a thousand.

## 2. Ground rules

1. **Other live apps run on this server.** Never stop, edit or remove anything outside this project. Look first.
2. **Python standard library only** for the backend: no pip packages, Docker or database. Python 3.9 or newer.
3. **Plain HTML, CSS and JavaScript** for the frontend: no framework, no build step, no CDN. Libraries and fonts are
   saved in `public/vendor/`.
4. **Never request TUB's live feeds more than once every 30 seconds.** Enforce this in code as a hard minimum. Another
   project using the feed reports that TUB asked for a moderate rate.
5. **Only fetch live data while someone is using the site.**
6. **The app listens on 127.0.0.1 only.** The public reaches it through the existing web server over HTTPS.
7. **It must be clearly unofficial.** Show "Site não oficial" under the title, always visible.
8. **Always distinguish live from scheduled.** Never present a timetable time as if it were live.
9. Don't copy code from metropolitano.pt or linhasdoporto.com, which inspired this. Neither gives a licence.
10. **Stop and ask Luís** before: using sudo for anything not listed here, opening firewall ports, changing shared
    configuration, or continuing when a check fails.

## 3. Architecture

```
TUB timetable (GTFS zip, daily) ─┐
TUB live feeds (every 30 s max) ─┼─> servidor.py ──> JSON API + static files ──> browser
OSRM road shapes (once, cached) ─┘   127.0.0.1:8090        nginx or Caddy       MapLibre + our 3D layer
                                                                                  │
OpenFreeMap map tiles ────────────────────────────────────────────────────────────┘ (browser loads directly)
```

```
autocarros-braga/
├── servidor.py               backend: feeds, timetable, calculations, HTTP
├── dados/                    created at runtime: tub.zip, estradas.json (never served, not in git)
├── public/                   the only folder served
│   ├── index.html  estilo.css  app.js
│   ├── mapa-estilo.js        map style (Appendix A)
│   ├── autocarros3d.js       3D buses (Appendix B)
│   ├── icone.svg  app.webmanifest
│   └── vendor/               MapLibre, fonts, their licences
├── tests/
│   ├── test_servidor.py
│   └── feed_simulado.py      fake live feed, for testing at night
└── deploy/                   service and web server files
```

Environment variables, all optional: `HOST` (127.0.0.1), `PORT` (8090), `DADOS` (./dados), `CONTACTO` (email added to the
User-Agent), `INTERVALO` (30, which is also the minimum), `URL_GTFS`, `URL_RT`, `URL_OSRM` (empty turns road lookups off).

## 4. Data sources

### 4.1 Timetable (GTFS)

`https://www.tub.pt/developer/gtfs/feed/tub.zip`: a zip of CSV files. As of December 2026: 80 lines, 2,016 stops
(1,875 where someone can board), about 3,790 trips and 122,000 stop times.

| File | Columns used |
|---|---|
| `stops.txt` | `stop_id`, `stop_name`, `stop_lat`, `stop_lon` |
| `routes.txt` | `route_id`, `route_short_name`, `route_long_name` (there are no colours) |
| `trips.txt` | `trip_id`, `route_id`, `service_id`, `trip_headsign`, `shape_id` |
| `stop_times.txt` | `trip_id`, `arrival_time`, `departure_time`, `stop_id`, `stop_sequence` |
| `shapes.txt` | `shape_id`, `shape_pt_lat`, `shape_pt_lon`, `shape_pt_sequence` |
| `calendar.txt` | `service_id`, `monday`…`sunday`, `start_date`, `end_date` |
| `calendar_dates.txt` | `service_id`, `date`, `exception_type` (1 adds, 2 removes) |

Read with encoding `utf-8-sig` and `skipinitialspace=True`. Files may sit in a subfolder of the zip, so match by file name.

### 4.2 Live data (GTFS-Realtime)

Base address: `https://mobibus-gateway.fleetaware.pt/gtfs-rt/feed`

- `/vehicle_positions.pb`: GPS position of each bus
- `/trip_updates.pb`: predicted time at each remaining stop

Both are protobuf. Write a small reader instead of adding a package. Wire format: each field starts with a varint key,
where `key >> 3` is the field number and `key & 7` the type (0 varint, 1 eight bytes, 2 length-delimited, 5 four bytes).
Signed values are 64-bit two's complement varints: subtract 2^64 when the value is 2^63 or more. Reject other types and
truncated messages with an exception, so an HTML error page is never taken for a feed.

| Message | Fields needed (number: meaning) |
|---|---|
| FeedMessage | 1: header · 2: entity (repeated) |
| FeedHeader | 3: timestamp |
| FeedEntity | 1: id · 2: is_deleted · 3: TripUpdate · 4: VehiclePosition |
| TripDescriptor | 1: trip_id · 3: start_date (YYYYMMDD) · 4: schedule_relationship (3 = cancelled) · 5: route_id |
| TripUpdate | 1: trip · 2: StopTimeUpdate (repeated) · 5: delay |
| StopTimeUpdate | 1: stop_sequence · 2: arrival · 3: departure · 4: stop_id · 5: schedule_relationship (1 = skipped, 2 = no data) |
| StopTimeEvent | 1: delay in seconds · 2: time (Unix) |
| VehiclePosition | 1: trip · 2: Position · 3: current_stop_sequence · 4: current_status · 5: timestamp · 7: stop_id · 8: VehicleDescriptor |
| Position | 1: latitude (float32) · 2: longitude (float32) · 3: bearing (float32) |
| VehicleDescriptor | 1: id · 2: label |

`trip_id` in the live feeds matches `trip_id` in the timetable.

### 4.3 Roads (OSRM)

`https://router.project-osrm.org`: free public routing on OpenStreetMap roads. Used only to fill gaps (section 7). It is a
shared service: one request at a time, 1.5 s apart, and cache every answer on disk forever.

### 4.4 Map tiles (OpenFreeMap)

`https://tiles.openfreemap.org`: free vector tiles, no key. The visitor's browser loads them directly.

**Do not use Google Directions or Google routes.** Google's terms forbid showing them on a map that isn't Google's.

## 5. Traps in the data

All of these were seen in the real data.

| Trap | What to do |
|---|---|
| Hours go past 24:00 (`25:10` is 01:10 the next day) | Convert to seconds after the start of the service day. That start is **noon minus 12 hours**, local time, which is right on clock-change days too |
| A trip has impossible times (up to `43:45`) | Ignore trips lasting over 3 hours, with times that go backwards, or with fewer than 2 stops |
| `calendar_dates.txt` stops in January 2019, so holidays look like normal days | On a public holiday with no exception listed, use Sunday service, as TUB did in the years listed |
| **No bus reports its direction** (bearing is always missing) | Take the direction from the route shape |
| Every vehicle has nearly the same timestamp | It is the feed's time, not each bus's own GPS time. Don't promise more precision than that |
| The feed changes every 30 to 45 s, and a bus typically covers 70 to 150 m in that time | Estimate positions in between (section 8) |
| About 1 in 8 trips has a shape that is missing or doesn't match its stops | Rebuild the route (section 7). **Never join stops with straight lines unless nothing else works** |
| Shapes contain long straight stretches | Check stretches over 150 m against the roads |
| Routes go along the same street twice, or loop round a roundabout to come back | Always match positions **in order along the route**, never just to the nearest point |
| Buses not yet on their trip are missing from the live feed | Show the timetable time, labelled as such |
| A bus can be off its route, or on a variation the timetable doesn't have | More than 50 m away: show the raw GPS position as a dot, with no 3D bus or estimate |
| Some vehicles have no trip or an unknown line | Skip them. They are usually going to or from the depot |
| Predictions can suddenly change by minutes | Show what the feed says. Don't smooth arrival times |

Public holidays: 1 Jan, 25 Apr, 1 May, 10 Jun, 24 Jun (São João, Braga only), 15 Aug, 5 Oct, 1 Nov, 1 Dec, 8 Dec, 25 Dec, plus
Good Friday, Easter Sunday and Corpus Christi (Easter + 60 days).

## 6. Backend (`servidor.py`)

### 6.1 Timetable

- Download on start if `dados/tub.zip` is missing or over 20 hours old. Check again every 6 hours in a background
  thread, or every 60 s while there is no timetable at all.
- Save to a temporary file, parse it fully, and replace the old one **only if it is valid**. If the download fails, keep
  using the old one. Keep the last error text so the site can show it.
- For each stop, keep a list of `(scheduled seconds, trip, index)` sorted by time. Leave out each trip's last stop, since
  nobody boards there.
- Lines sort by number. Lines and stops with no usable trips are left out.
- For each stop, keep its lines and its two most common destinations. This tells apart the two stops that share a name on
  opposite sides of a street.

### 6.2 Live data

- Fetch only when an API request needs it and the last attempt is over 30 s old. Use a lock: whoever arrives during a
  fetch waits for it instead of starting another.
- Fetch the two feeds independently, so one failing doesn't lose the other. On failure keep the previous data.
- Predictions count as live only if the feed is under 5 minutes old. Positions over 10 minutes old are dropped.
- Drop positions outside latitude 41.3 to 41.8 and longitude -8.7 to -8.1.
- HTTP: 30 s timeout, size limit, and a User-Agent such as `autocarros-braga/1.0 (contact)`.
- If Python has no CA certificates (python.org builds on a Mac), load `/etc/ssl/cert.pem`. **Never turn off certificate
  checks.**

### 6.3 Predicted times for one trip

First find which service day the trip belongs to: use `start_date` if present. If not, choose between today and
yesterday, whichever puts the middle of the trip closest to now.

Then go through the trip's stops in order:

1. Match updates to stops by `stop_sequence`, or by `stop_id` if it is missing.
2. A stop **before the first one with an update** has already been passed.
3. Status 1 means the bus skips that stop.
4. If the update has a time, delay = time − scheduled time. If it only has a delay, use that.
5. A stop without an update keeps the last known delay. Predicted time = scheduled time + delay.
6. With no stop updates at all but a trip-level delay, apply it to every stop. With neither, there is no prediction.

### 6.4 Next arrivals at a stop

- Look at service days yesterday, today and tomorrow. Start searching 1 hour before now in the timetable, to catch late
  buses.
- Include a trip if its service runs that day, or if it is in the live feed.
- Leave out trips that have passed the stop. Mark cancelled trips and skipped stops instead of hiding them.
- Keep arrivals from 30 s ago to 90 minutes ahead, sorted by time, at most 25.

### 6.5 HTTP server

`ThreadingHTTPServer` with daemon threads, HTTP/1.1, 30 s socket timeout.

- Serve files **only** from `public/`. Resolve the path and check that it is inside. Everything else is 404.
- Gzip responses over 1,000 bytes, except PNG and fonts.
- Cache: `vendor/` for 7 days, other files `no-cache`, `/api/rede` and `/api/malha` for 10 minutes, the rest of the API
  `no-store`.
- Send `X-Content-Type-Options: nosniff` and `Referrer-Policy: strict-origin-when-cross-origin`.
- Ignore broken connections quietly. Log other errors and return JSON with status 500, without internal details.
- `python3 servidor.py --verificar` checks the three sources without starting the site: OK or FALHOU for each, how old the
  feeds are, and how many buses on a trip match the timetable. Exit code 0 only if all three work.

## 7. Route shapes

Work with flat metres: 1° of latitude = 111,200 m and 1° of longitude = 83,300 m at Braga. Precompute the distance along
each shape.

A **pattern** is a shape plus its exact list of stops. There are about 410. Do all this once per pattern and cache it.

### 7.1 Matching stops to a shape, in order

For each stop, list every place where the shape passes within 60 m, merging places less than 30 m apart along the route.
Then choose one place per stop, never going backwards, with the lowest total cost:

- distance from the stop to the shape, in metres
- plus 0.05 × (distance along the route beyond 1.5 × the straight-line distance between the two stops)
- plus 0.01 × the distance along the route, for the first stop
- or 200 for leaving the stop unmatched

Keep only the 12 best partial solutions at each step. This handles streets used twice.

### 7.2 Building the route

- If fewer than 2 stops are unmatched, TUB's shape is good. Use it whole.
- Otherwise build it one pair of stops at a time, using the first that works:
  1. **This trip's own shape**, cut between the two stops.
  2. **Another line's shape** between the same two consecutive stops. If there are several, take the middle one by length.
  3. **OSRM roads** between the two stops.
  4. A straight line, only as a last resort.

A cut piece is valid if its length is between 0.9 × straight distance − 60 m and 3 × straight distance + 500 m.

With December 2026 data, 61 patterns need rebuilding, and only 57 pairs of stops need OSRM.

### 7.3 Asking OSRM

Send up to 40 stretches in one request, as consecutive pairs of points. The answer has one "leg" between each two points, so
use legs 0, 2, 4… and ignore the ones in between:

```
/route/v1/driving/{lon},{lat};{lon},{lat};...?overview=false&steps=true&geometries=geojson&continue_straight=false
```

For each stretch store its length, the larger of its two `waypoints[].distance` values, and its points, in
`dados/estradas.json`. Write to a temporary file and rename it, after every request. Give up for now after 3 failures in a
row. Never ask for the same stretch twice.

OSRM is for **cars**. Where only buses may go, as in parts of the centre, it takes a long detour. Refuse its answer unless:

| Use | Length allowed | Points must be within |
|---|---|---|
| Between two stops | 0.85 × straight − 10 m to 3.5 × straight + 20 m | 60 m of a road |
| Straight stretches over 150 m in a TUB shape | 0.85 × straight − 10 m to 1.2 × straight + 20 m | 25 m of a road |

When refused, keep TUB's line. Drop returned points within 8 m of either end, which avoids small kinks.

Run this in the background thread, starting with the missing pairs of stops. About 2,500 stretches take a few minutes the
first time and almost nothing afterwards. After each stage clear the cached routes and increase a counter (`desenho`), so
browsers know to redraw. Never check stretches that already came from OSRM.

## 8. Movement between GPS readings

This makes the buses move smoothly. The numbers were tuned with 13 real readings of about 70 buses. The average error at the
next reading is 104 m, against 181 m if the bus stands still.

### 8.1 On the server, once per new reading

For each bus on a known trip:

1. **Find how far along its route it is.** If the same bus had a reading on the same trip under 180 s ago, search only from
   60 m behind that point to 20 m/s × elapsed time + 300 m ahead. Otherwise search from 200 m before the previous stop to 200 m
   after the next one. If that fails, search the whole route.
2. If the closest point is over 50 m away, give no route. The bus is shown as a GPS dot.
3. `recent` = distance covered since the last reading ÷ time, between 0 and 14 m/s.
4. `pace` = the timetable's speed between the previous and next stop (allow at least 20 s), at most 12 m/s.
5. **`speed = 0.6 × recent + 0.2 × pace`**. With no previous reading, `speed = 0.6 × pace`.
6. Send the piece of route from 700 m behind to 90 s ahead (+60 m), the bus's position on it in metres, and the speed.

Calculate once per reading and share it between requests, under a lock. The same reading must never count twice.
Start again when the timetable or the route shapes change.

### 8.2 In the browser, about 30 times per second

- Target = position + speed × seconds since the reading, **up to 90 s**. After that the bus stops moving.
- Move the drawn bus towards the target at `speed + gap / 6` m/s, between 0 and 28. It never goes backwards: if it is ahead, it
  waits.
- When a reading arrives, find the drawn bus on the new piece of route. If it is within 40 m of it, and within 700 m of the
  target, continue from there. Otherwise jump along the route.
- Any sideways difference fades out over about 0.8 s. If it is over 400 m, jump at once.
- Direction: the line between the route points under the bus's front and back, turning smoothly (0.35 s).
- After the tab was hidden for over 2 s, place buses directly without animating.
- Use the server's clock (the `agora` field), not the visitor's.

## 9. API

All `GET`, all JSON. Times are Unix seconds. Coordinates are latitude, longitude.

| Address | Returns |
|---|---|
| `/api/estado` | `horario` (loaded?), `erro_horario`, `valido_ate`, `feed_veiculos`, `feed_previsoes`, `veiculos`, `agora` |
| `/api/rede` | `versao`, `linhas: [[id, number, name]]`, `paragens: [[id, name, lat, lon, [line ids], [destinations]]]` |
| `/api/veiculos` | `agora`, `feed`, `ao_vivo`, `versao`, `desenho`, `veiculos: [{id, viagem, linha, destino, lat, lon, hora, atraso, rota?, pos?, vel?}]` |
| `/api/paragem/<id>` | `agora`, `ao_vivo`, `passagens: [{viagem, linha, destino, hora, horario, vivo, suprimida, veiculo}]` |
| `/api/viagem/<id>` | `linha`, `destino`, `vivo`, `tracado`, `paragens: [{id, horario, hora, passou, saltada}]` |
| `/api/linha/<id>` | `sentidos: [{destino, hoje, tracado, paragens}]`: one per destination, busiest today first, using the most complete trip |
| `/api/malha` | `linhas`: every street with buses, without repeats, as encoded polylines (5 decimals), simplified to 2.5 m |

`atraso` is in seconds, positive when late. `versao` changes with a new timetable, `desenho` with better routes. Unknown ids
return 404. Before the timetable loads, return 503 with an `erro` message in Portuguese that includes the reason.

## 10. Frontend

Get the libraries without npm, with their licence files:

```
mkdir -p public/vendor /tmp/libs && cd /tmp/libs
curl -fsSLO https://registry.npmjs.org/maplibre-gl/-/maplibre-gl-5.24.2.tgz
curl -fsSLO https://registry.npmjs.org/@fontsource/barlow/-/barlow-6.0.1.tgz
curl -fsSLO https://registry.npmjs.org/@fontsource/barlow-condensed/-/barlow-condensed-6.0.1.tgz
```

From `maplibre-gl`: `dist/maplibre-gl.js`, `dist/maplibre-gl.css`, `LICENSE.txt`. From the fonts:
`files/barlow-latin-400-normal.woff2` and `600`, `files/barlow-condensed-latin-600-normal.woff2` and `700`, and `LICENSE`.

- Load `/api/rede` once, then `/api/veiculos` every 10 s. Pause while the tab is hidden and refresh on return.
- **Escape every text from the API** before putting it in HTML.
- Keep the view in the address: `#paragem/13`, `#linha/2`, `#autocarro/1077`. Back works, and each stop has a link that can go on
  a QR code. Use relative addresses for all files and API calls.
- Save favourite stops and the 2D/3D choice in `localStorage`, inside try/catch.
- Ignore late answers for a view the person has already left.
- Keep keyboard focus when a list refreshes.
- If WebGL is missing, search and arrival times must still work, with a short message where the map would be.

## 11. Map

Use Appendix A for the style. It is tested against MapLibre's validator, in light and dark.

- Centre `[-8.4245, 41.5507]`, zoom 15.2 (14.6 on phones), pitch 58°, bearing −18°.
- Limits: `[[-8.75, 41.36], [-8.1, 41.75]]`, zoom 10 to 20, maximum pitch 75°.
- `pixelRatio` at most 2, antialiasing on, compact attribution **always reachable**: OpenFreeMap, OpenMapTiles, OpenStreetMap, plus
  "Percursos TUB e OSRM".
- `setPadding` so the visible centre isn't under the panel: 394 px on the left on computers, 44% of the height at the bottom on
  phones.
- GeoJSON sources: `malha`, `rota`, `paragens`, `paragens-rota`, `escolhida`, `gps`, `eu`. Keep their data in variables. When the
  system switches between light and dark, call `setStyle` and add the sources and layers again on `style.load`.
- Insert the 3D bus layer just before the `nomes-paragens` layer.
- Our layers go above the buildings, so routes and buses are never hidden behind them.
- 2D button: pitch 0, bearing 0, buildings hidden.
- With a line or bus selected, fade the general network to 12% and hide the other stops.
- Tapping: a bus within 26 px wins, then a stop within 12 px.

## 12. 3D buses

Use Appendix B: a MapLibre custom layer that draws one hand-made bus model for all buses in a single instanced call. It needs
WebGL 2. Without it, show only the labels.

- **Size:** buses are larger than life when zoomed out.
  `mpp = 78271.517 × cos(41.55°) / 2^zoom`, then `scale = max(1.15, px × mpp / 12)`, with px = 20 below zoom 13, 26 below zoom 15, else 36.
- Multiply by 1.55 for the selected bus and by 0.8 for buses that don't matter in this view, drawn 80% greyed out.
- For the direction, use half the drawn length, between 6 and 80 m.
- Which buses matter: all on the home view, that line's buses on a line, those coming on a stop, the chosen one on a bus.

**Labels** are HTML buttons over the map, with the line number, above each bus:

- Put them in one container inside `map.getCanvasContainer()`, so dragging and zooming still work over them.
- Reposition them on MapLibre's `render` event with `map.project`.
- About every 400 ms, hide labels that overlap one already placed. The selected one always wins.
- The selected label also shows the next stop: "a chegar a Cabanas" or "Cabanas em 3 min".
- Without a route, the label has a dot below it, at the raw GPS position.
- Over 2 minutes without a new position: 55% opacity.

## 13. Camera

**Ride mode**, when a bus is selected: fly to it in 1.5 s at zoom 17.4 or more, pitch 64°, facing its direction. Then on each
frame use `jumpTo`, moving the centre smoothly (0.3 s) and the bearing slowly (1.6 s) so it doesn't cause dizziness.

- `jumpTo` cancels the person's own gestures. Pause following for 500 ms after any wheel, touch or mouse press.
- Dragging the map stops following and shows a "Voltar a seguir" button.
- Rotating by hand stops only the automatic rotation.
- Draw a small ring at the last real GPS position of the selected bus.

A stop: fly to it, then fit both the stop and the nearest coming bus. A line: fit the whole route at pitch 42°. If the person prefers
reduced motion, skip camera animations and update buses once per second.

## 14. Panels and text

All text in European Portuguese, informal ("tu"). Use exactly these where given.

**Panel**, top left, 376 px wide. On phones it is a bottom sheet of 44% of the height that opens to 88%.

- Title: **Onde anda o autocarro?** with, right below and always visible, **Site não oficial**
- Search box: "Paragem ou linha". Ignore accents and capitals, and match every word. `/` focuses it, Enter opens the first result,
  Escape goes home.

| View | Contents |
|---|---|
| Home | "**69** autocarros a circular" with a green dot. "As tuas paragens". "Perto de ti" (5 nearest, after asking). Lines with buses now, with how many. The rest folded under "Linhas sem autocarros agora (N)" |
| Stop | Name, number, destinations, "Guardar"/"Guardada", and the arrivals board |
| Line | Number, name, "N autocarros na estrada agora", a button per direction (first 2, the rest folded), and the stops |
| Bus | Number, destination, "**4 min atrasado** · último GPS há 32 s", and the next stops with times |

**Arrivals board**, designed like the electronic sign at a stop: dark background, amber condensed numbers.

| Case | Time | Below the destination |
|---|---|---|
| Live, under 1 min | A chegar | em tempo real, à hora |
| Live, under 60 min | 7 min | em tempo real, 3 min atrasado |
| Timetable only | 14:32, greyed | só horário, ainda sem GPS |
| Cancelled or skipped | Não passa | estava previsto às 14:32 |

Within 2 minutes either way counts as "à hora". Tapping a row opens that bus, or its line if it isn't live. Below, say when live data is
unavailable or when there are no buses in the next 90 minutes.

**Bottom bar** (a column at the top right on phones): "Perto de mim", clock, "GPS da TUB às 23:30", 2D/3D, compass, info.

**Info panel:** positions between readings are estimates. Arrival times are TUB's predictions and can be wrong. Buses are drawn larger
than real. The site is independent and not official. The visitor's location never leaves their device. Credits: Transportes Urbanos
de Braga, OpenStreetMap, OpenFreeMap, OpenMapTiles, MapLibre, OSRM.

**Errors** are shown in plain words with the real reason. "Sem ligação ao servidor" only when the server really can't be reached.

## 15. Look

- **Colours:** ink `#14213a`, amber `#ffb21a`, route blue `#2459b8` (`#6d9dff` in dark). Amber on ink is the signature, taken from bus signs.
- **Fonts:** Barlow for text. Barlow Condensed for the title, line numbers and times.
- Panels slightly translucent, with rounded corners and soft shadows. Follow the system's light or dark mode.
- Touch targets at least 40 px. Visible keyboard focus. Readable contrast. No sideways scrolling at 360 px wide.
- `icone.svg`: a simple front view of an amber bus on ink. `app.webmanifest`: name, short name "Autocarros", `lang` pt-PT, standalone.

## 16. Tests

`python3 -m unittest discover tests`, with no internet. Build a tiny GTFS zip in the test and encode the feeds by hand. Cover:

- Reading a feed, including negative delays, and rejecting an HTML page
- Timetable-only arrivals, and none at the last stop
- A late bus still listed after its scheduled time, with the delay carried to later stops and earlier stops marked as passed
- A cancelled trip, and a live feed that is too old to count
- A trip after midnight that belongs to the day before
- Holidays, including Good Friday and Corpus Christi. 1 January 2027 must use Sunday service
- Matching stops on a street used in both directions
- The speed formula, the same reading not counting twice, and no route for a bus 1 km away
- OSRM: used when missing, never asked twice, saved to disk, absurd detours refused

`tests/feed_simulado.py PORT` serves a fake live feed from the timetable: buses placed along their routes, with varied delays,
changing every 30 s. Run it with `URL_RT=http://127.0.0.1:PORT`. **Never use it on the public site.**

## 17. Build order

Finish and check each stage before the next. Commit to a local git repository after each one, with `dados/` ignored.

| # | Stage | Done when |
|---|---|---|
| 1 | Server check (18.1) | Luís confirmed this is the right server |
| 2 | Feed reader, timetable, `--verificar` | All three sources OK. By day, most buses on a trip match the timetable |
| 3 | Predictions, arrivals, API, tests | Tests pass. `/api/paragem/13` looks right |
| 4 | Route shapes | No missing piece is left straight without a reason. The log shows how many stretches were saved |
| 5 | Movement | `/api/veiculos` gives `rota`, `pos` and `vel` for most buses |
| 6 | Map, 3D buses, labels, camera | Buses drive along the streets, facing the right way |
| 7 | Panels, search, phone layout, dark mode | Every view in section 14 works |
| 8 | **Luís checks it privately** | He says yes |
| 9 | Publish (section 18) | Every check in 18.5 passes |

If a headless browser is already available, use it for screenshots and to catch JavaScript errors. Don't install one without asking.

For stage 8, Luís runs this **on his Mac** and opens http://127.0.0.1:8090. Replace the address with this server's SSH address:

```
ssh -L 8090:127.0.0.1:8090 deploy@SERVER
```

Ask him to check: Do buses face the way they move? Do they follow the streets? Do the times agree with the TUB Mobile app? Does it work in light
and dark?

## 18. Publish

Everything runs on **the server you are on now**, unless it says "Luís does this".

### 18.1 Check the server

```
hostname; whoami; lsb_release -ds; python3 --version
curl -s -4 https://ifconfig.me; echo
free -h; df -h ~
ss -ltnp | grep -E ':(80|443|8090) '
systemctl is-active nginx caddy apache2
ls /etc/nginx/sites-enabled /etc/caddy 2>/dev/null
```

Tell Luís the hostname and public IP and ask him to confirm. He has more than one server, and they must stay fully separate. If port 8090
is taken, choose a free one and use it everywhere. Check that no existing site uses `tub.singleuseapps.com`.

### 18.2 Run it as a service

Ask Luís if he wants a contact email sent with each request to TUB. It is polite and optional. Create `dados/` first, or the
service won't start. Adjust the user and paths if they differ.

`deploy/autocarros.service`:

```ini
[Unit]
Description=Braga live buses (autocarros-braga)
After=network-online.target
Wants=network-online.target

[Service]
# Adjust User and the three paths if the project lives somewhere else.
User=deploy
WorkingDirectory=/home/deploy/autocarros-braga
ReadWritePaths=/home/deploy/autocarros-braga/dados
ExecStart=/usr/bin/python3 servidor.py
Environment=HOST=127.0.0.1
Environment=PORT=8090
Environment=PYTHONDONTWRITEBYTECODE=1
# Contact sent with every request to TUB, so they know who is using the data:
#Environment=CONTACTO=you@example.com
Restart=always
RestartSec=5
MemoryMax=500M
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict

[Install]
WantedBy=multi-user.target
```

```
mkdir -p dados
sudo cp deploy/autocarros.service /etc/systemd/system/autocarros.service
sudo systemctl daemon-reload
sudo systemctl enable --now autocarros
sleep 10
systemctl status autocarros --no-pager
curl -s http://127.0.0.1:8090/api/estado
```

`"horario":true` means it is ready. `feed_veiculos` stays 0 until someone opens the site.

### 18.3 DNS (Luís does this)

In the control panel of **amen.pt**, for `singleuseapps.com`:

| Type | Name | Value |
|---|---|---|
| A | `tub` | this server's public IPv4 |

No AAAA record unless this server's IPv6 is known to work. Change nothing else. Wait until this shows the right IP:

```
getent ahostsv4 tub.singleuseapps.com
```

### 18.4 Web server and HTTPS

Use the web server already here. Don't install a second one. Back up any shared file before editing it, validate, then `reload`, never
`restart`.

**nginx**, `deploy/nginx.conf`:

```nginx
# Goes in /etc/nginx/sites-available/autocarros. Certbot adds the HTTPS part.
limit_req_zone $binary_remote_addr zone=autocarros:10m rate=20r/s;

server {
    listen 80;
    listen [::]:80;
    server_name tub.singleuseapps.com;

    location / {
        limit_req zone=autocarros burst=100 nodelay;
        limit_req_status 429;
        proxy_pass http://127.0.0.1:8090;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header Connection "";
        proxy_connect_timeout 5s;
        proxy_read_timeout 60s;
    }
}
```

```
sudo cp deploy/nginx.conf /etc/nginx/sites-available/autocarros
sudo ln -s /etc/nginx/sites-available/autocarros /etc/nginx/sites-enabled/autocarros
sudo nginx -t && sudo systemctl reload nginx
sudo certbot --nginx -d tub.singleuseapps.com --redirect
```

If `nginx -t` fails, remove the new link and check that it passes again.

**Caddy**: back up `/etc/caddy/Caddyfile`, add this block and leave the rest as it is:

```
# Add this block to the existing Caddyfile. Caddy gets the HTTPS certificate by itself.
tub.singleuseapps.com {
	reverse_proxy 127.0.0.1:8090
}
```

```
sudo caddy validate --config /etc/caddy/Caddyfile && sudo systemctl reload caddy
```

**Anything else** (Apache, Traefik, a tunnel): follow how the other apps here are set up, forwarding the whole hostname to
`http://127.0.0.1:8090`.

HTTPS is required, or browsers block "Perto de mim". If the site can't be reached from outside, check the server's firewall **and** the
hosting provider's. On Oracle Cloud that is the security list plus the server's iptables rules.

### 18.5 Check the public site

```
S=https://tub.singleuseapps.com
curl -sI http://tub.singleuseapps.com | head -3
curl -s -o /dev/null -w '%{http_code}\n' $S/
curl -s -o /dev/null -w '%{http_code}\n' $S/vendor/maplibre-gl.js
curl -s $S/api/veiculos | head -c 300; echo
for p in /../servidor.py /..%2fservidor.py /dados/tub.zip /deploy/nginx.conf; do
  curl -s -o /dev/null -w "$p %{http_code}\n" --path-as-is "$S$p"; done
ss -ltn | grep 8090
```

- [ ] HTTP redirects to HTTPS. The page and `maplibre-gl.js` return 200
- [ ] `/api/veiculos` has `"ao_vivo":true` and, by day, lists buses
- [ ] None of the four private paths returns 200
- [ ] Port 8090 listens on 127.0.0.1 only
- [ ] The other sites on this server still work
- [ ] `sudo systemctl restart autocarros` brings it back by itself

Then ask Luís to try it on his phone using **mobile data**: tap a bus, search for a stop, and use "Perto de mim".

### 18.6 Report back

Give Luís the address, which server it runs on, every file created or changed outside the project folder, and anything that failed,
was skipped or differs from this document.

## 19. Operate

```
systemctl status autocarros --no-pager
journalctl -u autocarros -n 50 --no-pager
curl -s http://127.0.0.1:8090/api/estado
```

- Changes in `public/` show on reload. Changes in `servidor.py` need `sudo systemctl restart autocarros`.
- Only the code needs backing up. Everything in `dados/` is rebuilt automatically.
- To take it offline: `sudo systemctl disable --now autocarros`, then remove this site from the web server, validate and reload.
- For scale: the tested version answered about 196 requests per second with 76 buses, using about 100 MB of memory. Each visitor makes one
  request every 10 s, so hundreds at once should be fine.

**Before promoting it widely**, Luís should ask TUB for permission. The timetable has no stated licence, no terms were found for the live
feed, and the address contains TUB's name. OSRM and OpenFreeMap are free, with no guarantees.

---

## Appendix A: `public/mapa-estilo.js`

Tested. Save it as it is. `estiloMapa(dark)` gives the base style. `camadasNossas(dark)` gives our layers: the first has an `antes` field, which
is the layer to insert it before and must be removed before calling `addLayer`.

```js
'use strict';
/* Desenho do mapa: dados do OpenStreetMap servidos pelo OpenFreeMap (esquema OpenMapTiles). */
const CORES = {
  claro: {fundo:'#eceff3', urbano:'#e6eaef', verde:'#d3e3cf', mata:'#c5d9c1', agua:'#a9c9e2', rua:'#ffffff', borda:'#d3d9e2', grande:'#ffffff', caminho:'#dde2e9',
    ferro:'#bcc4d0', predio:'#dfe3ea', predioAlto:'#cfd6e1', texto:'#4a5770', halo:'#f5f7fa', lugar:'#1f2c47', malha:'#8ea6cf',
    leito:'#ffffff', percurso:'#2459b8', paragem:'#ffffff', aro:'#2459b8', luz:.38},
  escuro: {fundo:'#121926', urbano:'#151d2c', verde:'#16291f', mata:'#152419', agua:'#0b2138', rua:'#2a3448', borda:'#0e1420', grande:'#36425a', caminho:'#222b3c',
    ferro:'#39445a', predio:'#263147', predioAlto:'#33405a', texto:'#94a3bf', halo:'#121926', lugar:'#d5deee', malha:'#3f5b8f',
    leito:'#0b111c', percurso:'#6d9dff', paragem:'#121926', aro:'#8db6ff', luz:.25}
};
function estiloMapa(escuro) {
  const c = CORES[escuro ? 'escuro' : 'claro'], om = 'openmaptiles';
  const z = (...p) => ['interpolate', ['exponential', 1.6], ['zoom'], ...p];
  const classe = (...x) => ['match', ['get', 'class'], x, true, false];
  const nome = ['coalesce', ['get', 'name:pt'], ['get', 'name']];
  const chao = ['!=', ['get', 'brunnel'], 'tunnel'];
  const via = (id, cl, larg, cor, extra = {}) => ({id, type:'line', source:om, 'source-layer':'transportation', filter:['all', chao, classe(...cl)],
    layout:{'line-cap':'round', 'line-join':'round'}, paint:{'line-color':cor, 'line-width':z(...larg)}, ...extra});
  const aumentar = (l, a) => l.map((x, i) => i % 2 ? x + a : x);
  const P = [10, .3, 14, 1.6, 16, 6, 18, 20, 20, 60], S = [12, .4, 14, 2.6, 16, 9, 18, 26, 20, 80], G = [9, .6, 12, 1.6, 14, 4, 16, 11, 18, 30, 20, 90];
  const menores = ['minor', 'service', 'busway', 'bus_guideway'], medias = ['secondary', 'tertiary'], grandes = ['motorway', 'trunk', 'primary'];
  return {
    version:8,
    sources:{[om]:{type:'vector', url:'https://tiles.openfreemap.org/planet'}},
    glyphs:'https://tiles.openfreemap.org/fonts/{fontstack}/{range}.pbf',
    light:{anchor:'map', position:[1.4, 220, 38], color:'#ffffff', intensity:c.luz},
    layers:[
      {id:'fundo', type:'background', paint:{'background-color':c.fundo}},
      {id:'urbano', type:'fill', source:om, 'source-layer':'landuse', filter:classe('residential', 'commercial', 'retail', 'industrial', 'suburb'), paint:{'fill-color':c.urbano}},
      {id:'verde', type:'fill', source:om, 'source-layer':'landcover', filter:classe('grass', 'farmland'), paint:{'fill-color':c.verde, 'fill-opacity':.55}},
      {id:'mata', type:'fill', source:om, 'source-layer':'landcover', filter:classe('wood'), paint:{'fill-color':c.mata, 'fill-opacity':.7}},
      {id:'parque', type:'fill', source:om, 'source-layer':'landuse', filter:classe('pitch', 'cemetery', 'stadium', 'playground'), paint:{'fill-color':c.verde}},
      {id:'agua', type:'fill', source:om, 'source-layer':'water', filter:chao, paint:{'fill-color':c.agua}},
      {id:'rio', type:'line', source:om, 'source-layer':'waterway', filter:chao, paint:{'line-color':c.agua, 'line-width':z(11, .6, 16, 3, 19, 10)}},
      via('caminhos', ['path', 'track'], [14, .4, 16, 1.4, 18, 4], c.caminho, {minzoom:14}),
      via('menores-borda', menores, aumentar(P, 1.4), c.borda, {minzoom:13}),
      via('medias-borda', medias, aumentar(S, 1.6), c.borda, {minzoom:12}),
      via('grandes-borda', grandes, aumentar(G, 2), c.borda),
      via('menores', menores, P, c.rua, {minzoom:12}),
      via('medias', medias, S, c.rua),
      via('grandes', grandes, G, c.grande),
      {id:'ferrovia', type:'line', source:om, 'source-layer':'transportation', filter:['all', chao, classe('rail')], paint:{'line-color':c.ferro, 'line-width':z(11, .6, 15, 1.6, 18, 4), 'line-dasharray':[4, 2]}},
      {id:'nomes-ruas', type:'symbol', source:om, 'source-layer':'transportation_name', minzoom:14.5, filter:['!', classe('path', 'track', 'service')],
        layout:{'symbol-placement':'line', 'text-field':nome, 'text-font':['Noto Sans Regular'], 'text-size':z(14, 10.5, 18, 14), 'symbol-spacing':320},
        paint:{'text-color':c.texto, 'text-halo-color':c.halo, 'text-halo-width':1.3}},
      {id:'predios', type:'fill-extrusion', source:om, 'source-layer':'building', minzoom:14, filter:['!=', ['get', 'hide_3d'], true],
        paint:{'fill-extrusion-color':['interpolate', ['linear'], ['coalesce', ['get', 'render_height'], 6], 4, c.predio, 40, c.predioAlto],
          'fill-extrusion-height':['interpolate', ['linear'], ['zoom'], 14, 0, 15, ['coalesce', ['get', 'render_height'], 6]],
          'fill-extrusion-base':['interpolate', ['linear'], ['zoom'], 14, 0, 15, ['coalesce', ['get', 'render_min_height'], 0]],
          'fill-extrusion-vertical-gradient':true, 'fill-extrusion-opacity':escuro ? .9 : .92}},
      {id:'lugares', type:'symbol', source:om, 'source-layer':'place', minzoom:10, filter:classe('city', 'town', 'village', 'suburb', 'quarter', 'neighbourhood', 'hamlet'),
        layout:{'text-field':nome, 'text-font':['match', ['get', 'class'], ['city', 'town'], ['literal', ['Noto Sans Bold']], ['literal', ['Noto Sans Regular']]],
          'text-size':['match', ['get', 'class'], ['city'], 19, ['town'], 16, 12.5], 'text-max-width':7, 'text-letter-spacing':.03,
          'symbol-sort-key':['coalesce', ['get', 'rank'], 20]},
        paint:{'text-color':c.lugar, 'text-halo-color':c.halo, 'text-halo-width':1.6}}
    ]
  };
}
/* Camadas nossas, por cima dos prédios para nunca ficarem tapadas. */
function camadasNossas(escuro) {
  const c = CORES[escuro ? 'escuro' : 'claro'];
  const z = (...p) => ['interpolate', ['exponential', 1.6], ['zoom'], ...p], redondo = {'line-cap':'round', 'line-join':'round'};
  const nomes = (id, fonte, min) => ({id, type:'symbol', source:fonte, minzoom:min,
    layout:{'text-field':['get', 'nome'], 'text-font':['Noto Sans Bold'], 'text-size':12.5, 'text-anchor':'left', 'text-offset':[.9, 0], 'text-max-width':11, 'text-optional':true},
    paint:{'text-color':c.lugar, 'text-halo-color':c.halo, 'text-halo-width':1.8}});
  return [
    {antes:'nomes-ruas', id:'malha', type:'line', source:'malha', layout:redondo, paint:{'line-color':c.malha, 'line-width':z(11, 1, 14, 2, 17, 5), 'line-opacity':.55}},
    {id:'rota-leito', type:'line', source:'rota', layout:redondo, paint:{'line-color':c.leito, 'line-width':z(11, 5, 14, 9, 17, 17, 20, 50)}},
    {id:'rota', type:'line', source:'rota', layout:redondo, paint:{'line-color':c.percurso, 'line-width':z(11, 3, 14, 5, 17, 10, 20, 30)}},
    {id:'paragens', type:'circle', source:'paragens', minzoom:15, paint:{'circle-radius':z(15, 3, 18, 7), 'circle-color':c.paragem, 'circle-stroke-color':c.aro, 'circle-stroke-width':z(15, 1.5, 18, 2.5)}},
    {id:'paragens-rota', type:'circle', source:'paragens-rota', paint:{'circle-radius':z(11, 2, 14, 4, 18, 8), 'circle-color':c.paragem, 'circle-stroke-color':c.percurso, 'circle-stroke-width':z(11, 1, 14, 2, 18, 3)}},
    {id:'escolhida', type:'circle', source:'escolhida', paint:{'circle-radius':10, 'circle-color':'#ffb21a', 'circle-stroke-color':'#14213a', 'circle-stroke-width':4}},
    {id:'gps', type:'circle', source:'gps', paint:{'circle-radius':5, 'circle-color':c.leito, 'circle-stroke-color':c.lugar, 'circle-stroke-width':2}},
    {id:'eu', type:'circle', source:'eu', paint:{'circle-radius':8, 'circle-color':'#1c6fe8', 'circle-stroke-color':'#ffffff', 'circle-stroke-width':3}},
    nomes('nomes-paragens', 'paragens', 16.4), nomes('nomes-rota', 'paragens-rota', 14.6), nomes('nome-escolhida', 'escolhida', 10)
  ];
}
if (typeof module !== 'undefined') module.exports = {estiloMapa, camadasNossas};
```

## Appendix B: `public/autocarros3d.js`

Tested. Save it as it is. Add it with `map.addLayer(camadaAutocarros(() => cena, dark), 'nomes-paragens')`, where `cena` is a list updated
each frame:

```js
{x, y,      // MercatorCoordinate.fromLngLat([lon, lat])
 rumo,      // direction in radians, clockwise from north
 escala,    // section 12
 apagado}   // 0 = full colour, 0.8 = greyed out
```

Call `map.triggerRepaint()` after updating it. The layer clears the depth buffer first, on purpose, so buildings never hide a bus.

```js
'use strict';
/* Autocarros em 3D: um único modelo, desenhado uma vez por autocarro na placa gráfica.
   Medidas em metros; x para a direita, y para a frente, z para cima. */
const COMPRIMENTO = 12;
function modeloAutocarro() {
  const v = [];                                  // posição(3) normal(3) cor(3) brilho(1)
  const cor = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16) / 255);
  const tri = (a, b, c, k, br) => {
    const u = b.map((x, i) => x - a[i]), w = c.map((x, i) => x - a[i]);
    const n = [u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0]], t = Math.hypot(...n) || 1;
    for (const p of [a, b, c]) v.push(...p, n[0] / t, n[1] / t, n[2] / t, ...k, br);
  };
  const quad = (a, b, c, d, k, br = 0) => { tri(a, b, c, k, br); tri(a, c, d, k, br); };
  // Prisma com os cantos cortados, visto de cima; "topo" encolhe a parte de cima.
  const prisma = (x, y0, y1, z0, z1, h, corte = .35, topo = 0, br = 0) => {
    const k = cor(h), f = e => { const X = x - e, A = y0 + e, B = y1 - e, c = corte;
      return [[X, A + c], [X, B - c], [X - c, B], [-X + c, B], [-X, B - c], [-X, A + c], [-X + c, A], [X - c, A]]; };
    const p = f(0), q = f(topo);
    p.forEach((a, i) => { const j = (i + 1) % 8, b = p[j]; quad([...a, z0], [...b, z0], [...q[j], z1], [...q[i], z1], k, br); });
    for (let i = 1; i < 7; i++) tri([...q[0], z1], [...q[i], z1], [...q[i + 1], z1], k, br);
  };
  const caixa = (x0, x1, y0, y1, z0, z1, h, br = 0) => {
    const k = cor(h), P = (x, y, z) => [x, y, z];
    quad(P(x1, y0, z0), P(x1, y1, z0), P(x1, y1, z1), P(x1, y0, z1), k, br); quad(P(x0, y1, z0), P(x0, y0, z0), P(x0, y0, z1), P(x0, y1, z1), k, br);
    quad(P(x1, y1, z0), P(x0, y1, z0), P(x0, y1, z1), P(x1, y1, z1), k, br); quad(P(x0, y0, z0), P(x1, y0, z0), P(x1, y0, z1), P(x0, y0, z1), k, br);
    quad(P(x0, y0, z1), P(x1, y0, z1), P(x1, y1, z1), P(x0, y1, z1), k, br);
  };
  const AMB = '#ffb21a', TINTA = '#14213a', VIDRO = '#26365a';
  prisma(1.2, -5.8, 5.8, .22, .5, '#1a2234', .3);                          // chassis
  prisma(1.27, -6, 6, .45, 1.35, AMB, .32);                                // carroçaria
  prisma(1.23, -5.95, 5.97, 1.35, 2.5, VIDRO, .32, .03, .55);              // vidros
  for (const y of [-4.6, -2.9, -1.2, .5, 2.2, 3.9]) caixa(-1.25, 1.25, y - .09, y + .09, 1.35, 2.5, AMB);
  caixa(-1.25, 1.25, -5.68, -5.2, 1.35, 2.5, AMB); caixa(-.95, .95, -6, -5.6, 1.35, 2.5, AMB);                            // painel traseiro
  prisma(1.27, -6, 6, 2.5, 2.86, AMB, .32, .14);                           // tejadilho
  caixa(-.85, .85, -3.9, -1.3, 2.86, 3.14, '#f4f6fa');                     // ar condicionado
  caixa(-.6, .6, .6, 1.8, 2.86, 2.95, '#dfe5ee'); caixa(-.6, .6, 3, 4.2, 2.86, 2.95, '#dfe5ee');
  caixa(-.85, .85, 5.9, 6.03, 2.34, 2.72, TINTA); caixa(-.7, .7, 6.03, 6.05, 2.43, 2.63, '#ffd27a', 1);   // letreiro
  for (const x of [-.86, .86]) {
    caixa(x - .2, x + .2, 5.95, 6.05, .68, .92, '#fffbe8', 1);             // faróis
    caixa(x - .17, x + .17, -6.05, -5.95, .7, 1.05, '#e5321f', .8);        // farolins
  }
  caixa(1.24, 1.29, 4.0, 5.1, .55, 2.4, VIDRO, .4); caixa(1.24, 1.29, -.9, .9, .55, 2.4, VIDRO, .4);      // portas à direita
  for (const y of [-3.3, 3.2]) for (const x of [-1.12, 1.12]) for (let i = 0; i < 10; i++) {              // rodas
    const a = i * Math.PI / 5, b = (i + 1) * Math.PI / 5, r = .5, k = cor('#0d1320'), s = Math.sign(x), X = x + s * .19;
    tri([X, y, r], [X, y + s * Math.cos(a) * r, r + Math.sin(a) * r], [X, y + s * Math.cos(b) * r, r + Math.sin(b) * r], k, 0);
    tri([X, y, r], [X, y + s * Math.cos(a) * .22, r + Math.sin(a) * .22], [X, y + s * Math.cos(b) * .22, r + Math.sin(b) * .22], cor('#aab4c4'), 0);
  }
  return new Float32Array(v);
}
/* cena(): lista de {x, y (mercator 0..1), rumo (rad), escala, apagado 0..1} */
function camadaAutocarros(cena, escuro) {
  const M = maplibregl.MercatorCoordinate;
  let gl, prog, sombra, vaoB, vaoS, inst, nB, dados = new Float32Array(0), u = {}, us = {};
  const VS = `#version 300 es
in vec3 p; in vec3 n; in vec4 c; in vec4 i; in vec2 j; uniform mat4 m; uniform float inflar; out vec3 vn; out vec4 vc; out float va; out vec2 vp;
void main(){ mat2 r = mat2(i.w, -i.z, i.z, i.w); vec3 q = p * j.x; vp = p.xy; vec2 d = r * q.xy;
  gl_Position = m * vec4(i.xy + d, q.z, 1.); vn = vec3(r * n.xy, n.z); vc = c; va = j.y; }`;
  const FS = `#version 300 es
precision highp float; in vec3 vn; in vec4 vc; in float va; in vec2 vp; uniform float noite; uniform vec3 neutro; out vec4 o;
void main(){ vec3 n = normalize(vn); float l = max(dot(n, normalize(vec3(-.45, -.55, .9))), 0.);
  vec3 dia = vc.rgb * (.78 + .32 * l); vec3 esc = vc.rgb * (.56 + .34 * l) + (vc.a > .75 ? vc.rgb * .6 : vec3(1., .8, .46) * vc.a * vc.a * 1.5);
  vec3 k = mix(dia + vc.rgb * step(.75, vc.a) * .4, esc, noite); o = vec4(mix(k, neutro * (.7 + .4 * l), va), 1.); }`;
  const FSOMBRA = `#version 300 es
precision highp float; in vec2 vp; in float va; in vec3 vn; in vec4 vc; uniform float noite; out vec4 o;
void main(){ vec2 d = max(abs(vp) - vec2(.95, 5.7), 0.); float a = 1. - smoothstep(0., 1.5, length(d)); a *= a * mix(.42, .6, noite) * (1. - .6 * va); o = vec4(vec3(.03, .05, .12) * a, a); }`;
  const compilar = (vs, fs) => {
    const pr = gl.createProgram();
    for (const [t, s] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]]) {
      const x = gl.createShader(t); gl.shaderSource(x, s); gl.compileShader(x);
      if (!gl.getShaderParameter(x, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(x));
      gl.attachShader(pr, x);
    }
    ['p', 'n', 'c', 'i', 'j'].forEach((a, k) => gl.bindAttribLocation(pr, k, a));
    gl.linkProgram(pr);
    if (!gl.getProgramParameter(pr, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(pr));
    return pr;
  };
  const malha = verts => {
    const vao = gl.createVertexArray(), b = gl.createBuffer();
    gl.bindVertexArray(vao); gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferData(gl.ARRAY_BUFFER, verts, gl.STATIC_DRAW);
    [[0, 3, 0], [1, 3, 12], [2, 4, 24]].forEach(([k, t, o]) => { gl.enableVertexAttribArray(k); gl.vertexAttribPointer(k, t, gl.FLOAT, false, 40, o); });
    gl.bindBuffer(gl.ARRAY_BUFFER, inst);
    [[3, 4, 0], [4, 2, 16]].forEach(([k, t, o]) => { gl.enableVertexAttribArray(k); gl.vertexAttribPointer(k, t, gl.FLOAT, false, 24, o); gl.vertexAttribDivisor(k, 1); });
    gl.bindVertexArray(null);
    return vao;
  };
  return {
    id:'autocarros', type:'custom', renderingMode:'3d',
    onAdd(mapa, contexto) {
      this.mapa = mapa; gl = contexto;
      if (!(gl instanceof WebGL2RenderingContext)) { this.semSuporte = true; return; }
      prog = compilar(VS, FS); sombra = compilar(VS, FSOMBRA); inst = gl.createBuffer();
      const m = modeloAutocarro(); nB = m.length / 10; vaoB = malha(m);
      const s = []; for (const [x, y] of [[-1, -1], [1, -1], [1, 1], [-1, -1], [1, 1], [-1, 1]]) s.push(x * 2.6, y * 7.4, .03, 0, 0, 1, 0, 0, 0, 0);
      vaoS = malha(new Float32Array(s));
      for (const [pr, o] of [[prog, u], [sombra, us]]) for (const k of ['m', 'noite', 'neutro']) o[k] = gl.getUniformLocation(pr, k);
    },
    onRemove() { if (prog) { gl.deleteProgram(prog); gl.deleteProgram(sombra); gl.deleteBuffer(inst); gl.deleteVertexArray(vaoB); gl.deleteVertexArray(vaoS); } },
    render(_, args) {
      const lista = cena();
      if (!prog || !lista.length) return;
      // Coordenadas relativas ao centro do mapa, para não perder precisão.
      const c = M.fromLngLat(this.mapa.getCenter()), e = c.meterInMercatorCoordinateUnits(), a = args.defaultProjectionData.mainMatrix, m = new Float32Array(16);
      for (let k = 0; k < 4; k++) { m[k] = a[k] * e; m[4 + k] = -a[4 + k] * e; m[8 + k] = a[8 + k] * e; m[12 + k] = a[k] * c.x + a[4 + k] * c.y + a[12 + k]; }
      if (dados.length < lista.length * 6) dados = new Float32Array(lista.length * 12);
      lista.forEach((v, k) => dados.set([(v.x - c.x) / e, (c.y - v.y) / e, Math.sin(v.rumo), Math.cos(v.rumo), v.escala, v.apagado], k * 6));
      gl.bindBuffer(gl.ARRAY_BUFFER, inst); gl.bufferData(gl.ARRAY_BUFFER, dados.subarray(0, lista.length * 6), gl.DYNAMIC_DRAW);
      gl.disable(gl.CULL_FACE); gl.disable(gl.STENCIL_TEST); gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA); gl.colorMask(true, true, true, true);
      // Os prédios não tapam os autocarros: num mapa interessa vê-los sempre.
      gl.depthRange(0, 1); gl.depthMask(true); gl.clearDepth(1); gl.clear(gl.DEPTH_BUFFER_BIT); gl.enable(gl.DEPTH_TEST); gl.depthFunc(gl.LEQUAL);
      const pintar = (pr, o, vao, n) => { gl.useProgram(pr); gl.uniformMatrix4fv(o.m, false, m); gl.uniform1f(o.noite, escuro ? 1 : 0); if (o.neutro) gl.uniform3fv(o.neutro, escuro ? [.27, .33, .45] : [.74, .78, .85]);
        gl.bindVertexArray(vao); gl.drawArraysInstanced(gl.TRIANGLES, 0, n, lista.length); };
      gl.depthMask(false); pintar(sombra, us, vaoS, 6);
      gl.depthMask(true); pintar(prog, u, vaoB, nB);
      gl.bindVertexArray(null);
    }
  };
}
```
