# Forage Log

A fast mushroom find logger. You set up your spots once, and the app fills in the weather by itself: total precipitation and mean temperature for every day at every spot, from Open-Meteo, going 5 years back. It then tells you what to look for, where, based on your own history.

- **Log**: pick a spot and add the containers you carried. A new entry starts with the same containers as your last trip. Fill each container separately (0–120 %, so heaped containers count) in one of two ways:
  - *List*: a slider per species. "Rest" fills the remaining space, and "Another like this" copies a container.
  - *Paint*: pick a mushroom, then drag up inside a container to fill it.

  Use "Nothing found" for empty trips, because those count as data too.
- **Now**: best bets for today or the next 6 days, current conditions per spot, and the season, rain and temperature window for each species. Finds near a spot count fully; finds far away (another climate) count very little (except species marked *Same time all over Finland*, such as pohjanmesisieni).
- **📍 Nothing here** (top of the Log tab): one tap logs an empty trip today at the nearest of your places (within 3 km, using the phone's position), with Undo. If several places are about equally close (places can be routes or areas), it asks which one, nearest first. One entry per place per day.

### How the predictions work
- **Season**: each find spreads over about ±12 days of the year, giving a smooth curve per species; no hard cut-offs. Tested on a 2022–2026 logbook by hiding one year at a time: a real find was in the top 3 bets on 87 % of trips (the old fixed windows: 59 %, and they hid about a third of real finds).
- **Place**: how often the species has been found at that spot, pulled towards how often it's found on all your trips until the spot has a few trips of its own (one lucky visit isn't "found here every time").
- **Weather**: finds alone can't show what weather is good (in that logbook, weather on find days looked just like the same weeks of other years). So until 20 in-season empty trips are logged it only nudges the order (±15 %). After that it compares trips that found something with empty ones, in dry / normal / wet and cold / normal / warm thirds for the time of year, and counts more as trips add up. A note appears when it's very dry for the time of year.
- **History**: filter by place, year and species. The Places overview shows each spot's hit rate and the weather before good and empty trips. Below that are the season charts and all entries (tap Edit to change one).
- **Setup**: spots (coordinates or 📍), containers, species (colour + pattern), home sync, backup, CSV import/export.

Data is kept in the browser on each device (IndexedDB). There are no accounts, no cloud and no tracking.

## Run it on your Bazzite computer

Get the code with git, so it can update itself later:

```bash
git clone https://github.com/Pronsutin/Foragelog.git ~/foragelog
cd ~/foragelog
python3 forage_sync.py --token pick-a-secret
```

On that computer, open **http://localhost:8765**.

To let phones on your Wi-Fi reach it, open the port once:

```bash
sudo firewall-cmd --permanent --add-port=8765/tcp && sudo firewall-cmd --reload
```

On each phone, open `http://<computer-ip>:8765` (run `ip -4 addr` to find the IP, e.g. 192.168.1.20). Then go to Setup, enter the token, and type a name for each person.

Shared data is kept in `~/.local/share/foragelog/data.json`, with a daily backup copy in `backups/` (the last 60 days are kept). The data lives outside the code folder, so updating or even deleting `~/foragelog` never touches it.

### Updates

The server keeps itself up to date: every 6 hours it checks GitHub for a newer version and installs it. In a git copy it uses `git pull`; in a plain folder it downloads the files. The web page then shows a **Reload** banner. Setup → App shows which version the computer runs and when it last checked. To turn this off, start the server with `--no-update`.

### Run in the background and update itself

This starts the server when you log in. It also restarts it once a day, and every start first downloads the newest version from GitHub. After that you never have to update the computer by hand.

```bash
mkdir -p ~/.config/systemd/user
cat > ~/.config/systemd/user/foragelog.service <<EOF
[Unit]
Description=Forage Log sync

[Service]
# get the newest version first (the "-" means: carry on if offline)
ExecStartPre=-/usr/bin/git -C %h/foragelog pull --ff-only -q
ExecStart=/usr/bin/python3 %h/foragelog/forage_sync.py --token pick-a-secret
Restart=always
RestartSec=5
# restart once a day, which also pulls updates
RuntimeMaxSec=1d

[Install]
WantedBy=default.target
EOF
systemctl --user daemon-reload
systemctl --user enable --now foragelog.service
loginctl enable-linger $USER   # keep it running even when you're logged out
```

To update right away: `systemctl --user restart foragelog`. To see what it's doing: `journalctl --user -u foragelog -e`.

## Desktop widget (KDE Plasma)

The home server works out the best bets itself, using the same calculations as the app's Now tab, and keeps its own weather for your places. A small Plasma widget shows the result: the top best bets, and the conditions at your most-visited places (rain over 14 days, temperature over 7 days, rain forecast for the next 7 days). Out of season it says what comes next. It refreshes every 10 minutes; click 🌐 in it to open the full app.

Install it once (the server must be running from `~/foragelog`):

```bash
kpackagetool6 -t Plasma/Applet -i ~/foragelog/plasmoid
```

Then right-click the desktop → **Add Widgets…** → search **Forage Log** → drag it onto the desktop. Right-click it → *Configure* to change the server address or how many bets and places it shows. When the server updates itself it also updates the widget; the new look appears after the next login.

The widget reads `http://localhost:8765/api/widget`, which needs no token from the computer itself; other devices still need the token.

## Language

Setup → *Language / Kieli*: Automatic (follows the phone or browser), English or Suomi. The Finnish texts are in `app/i18n/fi.js`: English on the left, Finnish on the right. The server and both widgets use the same file, so a correction there fixes everything. The built-in species, containers and "Other place" show their Finnish names until you rename them.

## Home place

Setup → Locations → **🏠 Set as home** on one place. The 7-day averages on the Now tab then use your places within about 75 km of home, and "what comes next" is worked out around it. Without a home place, the app picks the biggest cluster of your places by itself, so far-away trips don't skew the numbers.

## Record mushrooms

At the very bottom of the Log tab, **🏆 Record mushroom** (folded away) logs a weighed mushroom: species, grams, who found it, and the date. History lists the records per species, and the phone widget shows them off in winter. They sync like everything else.

## Phone widget (Android)

A slim home-screen widget, 3×1 and resizable: long-press the home screen → **Widgets** → **Forage Log**.

- **In season** it shows only the best bet: colour dot, species · place, and a short line such as `rain 42 mm ✓ · 15.2 °C ✓ · found 6/9`.
- **Out of season** it fades slowly (about 10 s per slide) through *Next up*, fun facts from your log (most collected species, most visited place, best season, biggest haul), your 🏆 record mushrooms, and what your log says about each species (season, usual rain and temperature).
- Tap it to open the app.

The app refreshes the widget whenever you use it, anywhere. On home Wi-Fi the widget also fetches a fresh summary from the home server about once an hour (using the server address and token from Setup).

## How sync works

Each device saves everything locally. Whenever a device can reach the home server (at startup, after each save, and every 2 minutes) it sends its records and gets everyone's back. If the same entry was edited on two devices, the newest edit wins. Deleted items are kept as tombstones so a deletion syncs too. If a device can't reach the server, nothing happens; it just tries again later.

## Known limits of this web version

Browsers only allow GPS and offline install on https pages or on `localhost`. When the phone opens the app at `http://192.168.x.x`:
- the 📍 button doesn't work, so type or paste the coordinates (e.g. from OpenStreetMap)
- the page needs the home server to load. It can't be opened in the forest without signal. Data you have already logged is safe either way.

The Android build (below) removes both limits.

## Importing the old logbook

Use Setup → Import old logbook (CSV), with columns `date,location,species,liters,note` (Finnish headers `pvm;paikka;laji;litrat;huom` also work). Put one row per species per trip. A row with an empty species and 0 liters means an empty trip. After importing, add coordinates to the new spots and the weather for those old dates is fetched automatically.

## Android app

GitHub builds the app automatically whenever the code changes (see `.github/workflows/android.yml`). Each build appears under **Releases** as `ForageLog-<version>.apk`. The version comes from `version.txt`: small changes raise the second number (5.1 → 5.2), bigger ones the first (5.2 → 6). A build stops if its version was already released, so remember to raise the number with every change to the app.

- **Updates:** once a day the app checks GitHub for a newer build. If there is one, a banner on the Log tab has an **Update** button that downloads it, and you tap Install. Setup → *Check for updates* checks right away.
- **Install:** open the Releases page on your phone and download the newest APK. Tap it to install; Android will ask you to allow installing from your browser once. A newer build installs over the old one and keeps your data.
- **First start:** go to Setup and enter the server address (`http://192.168.x.x:8765`), the token and your name. Your data comes over from the home server the first time it syncs. The Android app keeps its own copy and doesn't share it with the browser version.
- **Backups:** "Export backup" opens Android's share menu, so you can save the file to Files or send it anywhere.
- **Signing key:** the builds are signed with `build/debug.keystore.b64`, a key the first build creates and saves. This is fine for private testing, but a public F-Droid release should not reuse it (F-Droid signs apps with its own key anyway).
