# Riyadh Barometer: a watch on your desktop that tells you when to open a boutique

![The widget on a Mac desktop](docs/widget.png)

**[Watch the 40-second film (1080p)](https://github.com/ililililililla/riyadh-barometer/releases/download/v1.0/Riyadh_Barometer_Film_1080p.mp4)**

**The idea.** Furlan Marri, an independent Geneva watchmaker, was weighing a boutique in Riyadh while the
region's security situation kept changing. A report would be out of date within weeks, and nobody reads a
dashboard every morning. So, in an Albert School project with Furlan Marri, we turned the decision into the object
the company knows best: a watch. It sits on the desktop, tells the time with blued hands, and its red hand
is a barometer for the opening decision: **red = wait, yellow = prepare (hub, carriers, licence), green = open.**

## How it works

```
GitHub Actions (every 3 days)
   ├─ Tavily web search per topic ─┐
   ├─ GDELT open news headlines ───┼─> Gemini answers NEUTRAL fact questions,
   └─ GOV.UK travel advice API ────┘    citing only URLs from the collected material
                                          │
                     our own rules, applied locally (not by the model)
                                          │
                                     data.json  ──(read-only GitHub token)──> every installed widget
                                                                               needle moves + notification
```

- **Six signals** drive the needle: no strike on Riyadh for 6 months plus a Saudi–Houthi truce; Hormuz traffic
  at 80% or more of 2025 for 90 days (IMF PortWatch); SWISS and Lufthansa flying to Riyadh again for 3 months
  with eased travel advice; no carrier suspensions and the DHL war surcharge removed; insurers quoting war
  cover; at least 3 of 8 luxury peers (Cartier, VCA, Rolex, Omega, LV, Dior, Hermès, Chanel) open again.
  Red flags can force the needle back.
- **Several AI and data services, each doing one job.** Tavily finds the articles, GDELT and GOV.UK give open
  data, Gemini only extracts facts, and the thresholds that turn facts into a verdict live in our code. The
  questions sent to the model never mention the client or the decision.
- **A bad run can never move the needle.** A status only changes when the model returns a usable answer
  backed by sources from the collected material; any failure keeps the last verdict. Facts are remembered
  between runs, because GDELT only reaches back about 3 months while some rules need 6.
- **Keys stay out of laptops.** The Gemini and Tavily keys live only in GitHub secrets; the widgets download
  `data.json` with a fine-grained, read-only token.

## The design

The watch is built from photographic layers of a real dial (`base`, `hour`, `minute`, `needle`, `hub`),
rotated live in React, so it looks like a product, not a chart. Click the watch to open the signals tab
with the evidence behind each status; a dot and a macOS notification appear when something changes; drag it
anywhere and it stays there. It runs on [Übersicht](https://tracesof.net/uebersicht/), so it lives on the
desktop itself rather than in a browser tab.

## Repository

| Path | What |
|---|---|
| `riyadh-barometer.widget/` | The widget: `index.jsx` (React), `fetch.sh` (pulls the latest data every 10 minutes, keeps the last good copy offline), `data.json`, image and font assets |
| `updater/update.py` | The news check: collection, neutral fact questions, local rules, safe write of `data.json` |
| `updater/.github/workflows/update.yml` | The schedule (move to `.github/` at the repository root to activate) |
| `updater/SETUP.md`, `updater/make_widget_zip.sh` | Setting up keys and building the shareable live widget |
| `INSTALL.txt` | Installing the widget on a Mac |

Built with Python, GitHub Actions, Gemini, Tavily, GDELT, the GOV.UK content API, React (Übersicht) and shell.
The watch images are Furlan Marri's and are used for this project.
