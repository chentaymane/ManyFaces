<p align="center">
  <img src="web/logo.png" width="80" height="80" alt="" />
</p>

<h1 align="center">ManyFaces</h1>

<p align="center">
  <strong>Be the buyer on a phone and the admin on a desktop. At the same time, on one computer.</strong><br />
  A local dashboard for isolated desktop and mobile browser profiles.
</p>

<p align="center">
  <a href="https://github.com/chentaymane/ManyFaces/actions/workflows/tests.yml"><img src="https://github.com/chentaymane/ManyFaces/actions/workflows/tests.yml/badge.svg?branch=main" alt="Regression tests" /></a>
  <img src="https://img.shields.io/badge/python-3.12%2B-3776AB" alt="Python 3.12 or newer" />
  <img src="https://img.shields.io/badge/runs%20on-Windows%20%7C%20macOS%20%7C%20Linux-555" alt="Runs on Windows, macOS and Linux" />
  <a href="https://github.com/chentaymane/ManyFaces/stargazers"><img src="https://img.shields.io/github/stars/chentaymane/ManyFaces?style=flat&color=b1a3ff" alt="GitHub stars" /></a>
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="docs/demo.mp4">15-second video</a> ·
  <a href="docs/guide.md">User guide</a> ·
  <a href="CHANGELOG.md">Changelog</a> ·
  <a href="CONTRIBUTING.md">Contributing</a>
</p>

[![The ManyFaces dashboard: creating an emulated Pixel profile, then searching for both checkout profiles](docs/demo.gif)](docs/demo.mp4)

Each profile keeps its own cookies, logins, site data, device settings and proxy. Close it, reopen it next week, and you are still signed in, without signing out anywhere else. Everything stays on your machine: there is no account and no cloud service.

## What you can do

- **Run separate sessions side by side.** Every profile has its own browser data folder.
- **Pick the right engine for each profile.** Chromium, Camoufox (Firefox-based), or real Chrome in the Android emulator.
- **Test phone layouts.** Choose a Pixel, Galaxy or iPhone preset with matching screen, touch and pixel density.
- **Take snapshots.** Save a signed-in state, break things, then restore it in a couple of clicks.
- **Stay organized.** Search, tag, filter, bulk-create and see which profiles use the most disk space.
- **Automate.** Drive a saved profile from Python with the Playwright API.

## Quick start

You need Git and Python 3.12 or newer. On Debian or Ubuntu, also run `sudo apt install python3-venv`.

**1. Get the code and create a virtual environment.**

```sh
git clone https://github.com/chentaymane/ManyFaces.git
cd ManyFaces
```

| Terminal | Create the environment | Activate it |
| --- | --- | --- |
| macOS or Linux | `python3 -m venv .venv` | `source .venv/bin/activate` |
| Windows PowerShell | `py -m venv .venv` | `.\.venv\Scripts\Activate.ps1` |

**2. Install and open the dashboard.**

```sh
python -m pip install -r requirements.txt
python -m playwright install chromium
python run.py
```

The dashboard opens in your browser. If it doesn't, visit the address printed in the terminal. Press **Ctrl+C** to stop. Next time, `./start.sh` or `START.bat` is enough.

**3. Try it.**

1. Select **New profile**, name it `Checkout desktop`, choose **Chromium**, and save.
2. Select **New phone → Emulated**, name it `Checkout mobile`, choose **Google Pixel 6**, and select **Create**.
3. Select **Launch** on both rows and open your site in each window.

## Choose an engine

| You want to | Use | Setup |
| --- | --- | --- |
| Compare desktop and phone layouts | Chromium | Included in the quick start |
| Test in a Firefox-based browser | Camoufox | Select **Download engine** in the dashboard (about 1.3 GB) |
| Test Chrome on real Android | Android emulator | **New phone → Android emulator**; allow 4–5 GB per profile |

## Snapshot or export?

| | Snapshot | Export |
| --- | --- | --- |
| Settings, fingerprint, proxy | Yes | Yes |
| Logins, history, site data | Yes | No, only staged cookies |
| Use it to | Return a profile to an earlier state | Move settings to another computer |
| Where | **More → Snapshots** | Select profiles, then **Export** |

Snapshots cover Chromium and Camoufox profiles. [More about snapshots](docs/guide.md#snapshots)

## Automate a profile

```python
from antidetect.automate import launch

with launch("<profile-id>", headless=True) as browser:
    page = browser.new_page()
    page.goto("https://example.com")
    print(page.title())
```

This uses a saved Camoufox profile. The running server also documents its HTTP API at `/docs`.

## How it is built

| Part | Technology | Location |
| --- | --- | --- |
| Server and engine control | Python, FastAPI, Playwright | [antidetect/](antidetect/) |
| Dashboard | Plain HTML, CSS and JavaScript, no build step | [web/](web/) |
| Storage scanner (optional) | Go | [cmd/manyfaces-storage/](cmd/manyfaces-storage/) |
| Snapshot archiver (optional) | Rust | [crates/manyfaces-snapshot/](crates/manyfaces-snapshot/) |

The Go and Rust helpers only make large profiles faster to measure and back up. Without them, ManyFaces does the same work in Python. [Build the helpers](docs/guide.md#native-helpers)

## Privacy and responsible use

Data lives in `~/.antidetect/`, readable only by your user account on macOS and Linux. Snapshots and exports can contain live logins and proxy passwords, so treat them like passwords. The server listens on this computer only and rejects requests from other websites.

Only use accounts and systems you are authorized to use, and follow the terms of the sites you test. See [SECURITY.md](SECURITY.md) to report a vulnerability.

## Get involved

- **Something failed?** [Report it](https://github.com/chentaymane/ManyFaces/issues/new?template=bug_report.md) with your OS, Python version and the step that failed.
- **Missing a workflow?** [Describe it](https://github.com/chentaymane/ManyFaces/issues/new?template=workflow.md).
- **Want to contribute?** Start with [CONTRIBUTING.md](CONTRIBUTING.md).
- **Did it save you time?** Star the repository so other testers can find it.
