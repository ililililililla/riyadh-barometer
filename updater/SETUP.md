# Riyadh barometer: automatic news check every 3 days

How it works: GitHub runs `update.py` every 3 days. It asks Gemini (with Google Search) neutral public
questions, applies our rules locally, and saves `data.json` in this private repository. Every installed
widget downloads that file every 10 minutes (read-only key), so all needles move together.

The Gemini key lives ONLY in GitHub (as a secret). It is never on anyone's laptop.

## 1. Gemini API key (free)
aistudio.google.com → sign in (ideally a team/project Google account) → **Get API key** → **Create API key**.
Copy it. Do not paste it in chats or emails.

## 2. Private GitHub repository
github.com → sign up / sign in → **New repository** → name `riyadh-barometer` → **Private** → Create.
Upload the contents of this folder (`update.py`, `data.json`, and the `.github/workflows/update.yml` file,
keeping that folder path). Easiest: **Add file → Upload files**, drag everything in, including the `.github` folder.
(On a Mac, press Cmd+Shift+. in Finder to see the hidden `.github` folder.)

## 3. Store the Gemini key in the repository
Repository → **Settings → Secrets and variables → Actions → New repository secret**
Name: `GEMINI_API_KEY`   Value: the key from step 1.
(Optional: **Variables** tab → `GEMINI_MODEL` to pick a specific Gemini model; default is `gemini-flash-latest`.)

## 4. First run
Repository → **Actions** → enable workflows if asked → **Update Riyadh barometer** → **Run workflow**.
After 1–2 minutes it should be green and `data.json` shows today's date in "checked".
If it is red, open the run: the log says what failed (usually the key or the model name).

## 5. Read-only key for the widgets
GitHub → your profile picture → **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**
- Repository access: **Only select repositories** → `riyadh-barometer`
- Permissions → Repository permissions → **Contents: Read-only** (nothing else)
- Expiration: the longest GitHub offers you (set a calendar reminder to renew it)

## 6. Build the shareable zip
Terminal, in this folder:
    sh make_widget_zip.sh YOUR-GITHUB-NAME/riyadh-barometer
Paste the read-only token when asked. It checks the token, builds `07_riyadh_barometer_widget_live.zip`,
and connects your own installed widget too. Send that zip to the team (Mac + Übersicht, see INSTALL.txt).

## Day to day
- Nothing to do. Every 3 days: check → `data.json` updated → widgets update within 10 min → notification if a status changed.
- Manual check any time: Actions → Update Riyadh barometer → Run workflow.
- History of every check: the repository's commit list on `data.json`.
- Signal 6 (luxury peers back in Riyadh) is updated from public news. It stays "unknown" until the news says something about those boutiques; you can correct it by hand in `data.json` (pencil icon in GitHub).
- GitHub emails you if a run fails.

## What can stop it
- Read-only token expires → widgets keep showing the last verdict. Create a new token, rebuild the zip, re-send
  (or tell people to replace `remote.env` in their widget folder).
- Gemini free-tier limits/terms change or the model name is retired → run fails, last verdict kept. Set `GEMINI_MODEL`.
- Free-tier terms: Google may use free-tier prompts to improve its products. The questions are neutral and never
  mention the project or client. Enabling billing in AI Studio makes it paid-tier/private with no code change.
