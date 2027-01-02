# Onde anda o autocarro?

Live 3D map of Braga's city buses: https://tub.singleuseapps.com

**Unofficial.** Not connected to TUB (Transportes Urbanos de Braga). The site is in European Portuguese.

- `servidor.py`: backend, Python standard library only. Reads TUB's timetable and live feeds, serves the API and `public/`.
- `public/`: plain HTML, CSS and JavaScript, with MapLibre and the fonts saved in `vendor/` with their licences.
- `copiar_registo.py`: weekly backup of the tracking database, notifications, messages and the notification key.
- `deploy/`: systemd service and Caddy block. `BUILD.md`: the original specification.
- `dados/`: created at runtime and not in git. `registo.db` in it can't be rebuilt.

## Run

    python3 servidor.py                          # http://127.0.0.1:8090
    python3 servidor.py --verificar              # check the data sources
    python3 -m unittest discover tests           # tests, no internet needed

## Daily tracking

With `REGISTO=1` the server records every bus all day in `dados/registo.db`, asking for positions once a minute when nobody is visiting.
Reports (add a date and/or `--csv`):

    python3 servidor.py --quilometros            # km and hours per bus
    python3 servidor.py --viagens                # every trip
    python3 servidor.py --paragens               # average time at each stop
    python3 servidor.py --transito               # bus speed by hour on the streets listed in TROCOS

The app shell (`public/casca.js`) puts the bar, the menu, the position and the notifications on every page. Pages: `/rotas` (routes, fare zones, timetables), `/perto` (stops, ticket offices, agents), `/avisos` (notifications), `/apoio` (contacts and form), `/informacoes` (TUB's published contacts).

- **Journeys** (`/caminho`): `caminhos.py` finds the earliest arrival with up to 2 changes (RAPTOR), using the timetable, live predictions and known detours. The phone sends only nearby stop numbers, never a position. Streets and places are searched on the phone in `public/lugares.json` (© OpenStreetMap contributors, ODbL).
- **Next bus** (`/proximo`): the nearest stop, or any other.
- **Follow a bus:** one trip up to one stop, kept only on the phone (`App.seguir` in `public/casca.js`), with a bar on every page and a view on the map (`/#seguir`).
- **Languages:** the pages are written in Portuguese. `public/idioma.js` swaps the texts for the English ones in `public/en.js`. New text needs an entry there.
- **Notifications:** `comunicar.py` uses Web Push without a payload; the phone fetches the text. It needs the `openssl` command. The signing key is created in `dados/vapid.pem`: losing it means everyone has to turn notifications on again. The server never receives a position, only the nearest stop's number.
- **Detours:** `Desvios` in `servidor.py` compares the last 5 days of GPS with the planned streets. Stops that buses stopped serving are marked on the pages, send no notifications, and their false passing times stay out of the averages. A stop clears itself once buses are seen there again.
- **Events** (`/eventos`): `Eventos` records, for each trip, every time a bus leaves its planned street or stands still mid-route for longer than usual (table `eventos` in `registo.db`).
- **Messages:** `python3 servidor.py --mensagens` lists what people sent through the form. They hold personal data and stay in `dados/mensagens.db`. To get a notification for each one, turn notifications on in the app, then run `python3 servidor.py --avisar-me`: it picks the phone that used the app last.
- `public/locais.json`: TUB's ticket offices and agents, copied from tub.pt on 1 January 2027.

The page `/instalar` explains how to add the site to a phone's home screen. `deploy/icones.py` redraws the PNG icons from `public/icone.svg`.

The chart button on the map opens `/estatisticas`: a summary of the last full day, with tabs for the ranking, the delays and the slow sections.

The page `/ranking` shows who runs latest by day, week or month: lines, buses, stops and sections. The criterion is in one place, `Atrasos.criterio` in `servidor.py`.

The page `/atrasos` compares the official timetable with the time each bus really passed: by line, stop, bus, hour and day. It also shows where along each route time is lost and gained, and ranks the most delayed lines and buses by day, week and month. Every passing time carries a quality measure: those computed across a signal gap of more than 2 minutes are left out, and each day shows how many scheduled trips were really seen.

TUB sometimes runs another day's timetable without saying so in its file (on 31 December 2026 it ran the Saturday one). The recorder notices this from the trips it sees and notes the day in `dados/dias.json`, which can also be edited by hand.

The page `/trocos` is a flat map of the sections between stops where buses lose most time, by hour and type of day.
Once there is enough history, the map also shows the usual delay for buses that have no live data yet.

Speeds are those of buses, stops included. They are not car speeds.

## Data

Timetable and positions: TUB. Map: OpenStreetMap contributors, OpenMapTiles, OpenFreeMap. Road shapes: OSRM.

If you run your own copy, please keep the limits in `servidor.py`: TUB's feeds at most once every 30 seconds, and OSRM one request at a time.

## Licence

The code is under the MIT licence (`LICENSE`). It does not cover TUB's data, the map data, or the libraries and fonts in `public/vendor/`, which keep their own licences.

On `/trocos` visitors can also draw an area (with Terra Draw) and see bus speed, lost time and delay inside it, hour by hour.

The page `/rever` replays a day: every bus moving along its route, coloured by delay.

The background map of the Braga area is copied once a month from OpenFreeMap to `dados/mapa.mbtiles` and served from `/mapa/`, so visitors do not depend on another site. Without that file, the browser loads it from OpenFreeMap.

`deploy/enviar_github.sh` pushes new commits once a day from cron. It stops if they contain a key or any text listed in `dados/privado.txt` (one per line, never in git).
