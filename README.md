<p align="center">
  <img src="web/logo.png" width="72" height="72" alt="" />
</p>

<h1 align="center">ManyFaces</h1>

<p align="center"><strong>Keep desktop and mobile browser sessions separate on one computer.</strong></p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="docs/demo.mp4">15-second video</a> ·
  <a href="docs/guide.md">User guide</a> ·
  <a href="#how-to-help">How to help</a>
</p>

Testing a checkout flow? Stay signed in as a buyer on mobile and a store admin on desktop. ManyFaces saves each profile’s cookies, local storage, and device settings separately, so you can reopen either session without signing out of the other.

[![ManyFaces dashboard showing a new emulated Pixel profile named Checkout mobile, then a search that finds both desktop and mobile checkout profiles](docs/demo.gif)](docs/demo.mp4)

[Download the MP4](docs/demo.mp4?raw=true) · [Dashboard screenshot](docs/screenshots/dashboard.png) · [Phone setup screenshot](docs/screenshots/new-phone.png)

## Quick start

Use Git and Python 3.12 on Windows, macOS, or Linux. These steps install Chromium for the demo. You can also explore the dashboard before installing a browser engine.

**1. Get the code and create a virtual environment.**

```sh
git clone https://github.com/chentaymane/ManyFaces.git
cd ManyFaces
```

| Terminal | Create the environment | Activate it |
| --- | --- | --- |
| macOS or Linux | `python3 -m venv .venv` | `source .venv/bin/activate` |
| Windows PowerShell | `py -m venv .venv` | `.\.venv\Scripts\Activate.ps1` |

**2. Install dependencies and open the dashboard.**

```sh
python -m pip install -r requirements.txt
python -m playwright install chromium
python run.py
```

Keep the terminal open. If a tab doesn’t open, visit the local URL printed in the terminal. Press **Ctrl+C** to stop the server.

**3. Recreate the demo.**

1. Select **New profile**, name it `Checkout desktop`, choose **Chromium**, and save.
2. Select **New phone → Emulated**, name it `Checkout mobile`, choose **Google Pixel 6**, and select **Create**.
3. Search for `checkout`. Both profiles should appear. Select **Launch** on each row to compare your site in both windows.

<details>
<summary>See the phone settings and completed dashboard</summary>

<p align="center">
  <img src="docs/screenshots/new-phone.png" width="380" alt="Emulated Google Pixel 6 selected in the New phone profile dialog" />
</p>

![Checkout desktop and Checkout mobile alongside two other sample profiles](docs/screenshots/dashboard.png)

</details>

## Choose a browser

| For this task | Choose | Setup |
| --- | --- | --- |
| Compare desktop and phone layouts | Chromium with optional phone emulation | Included in the quick start |
| Test a Firefox-based browser | Camoufox | Select **Download engine** in the dashboard |
| Test Chrome inside Android | Android emulator | Select **New phone → Android emulator → Create & boot** and allow 4–5 GB per profile |

Use tags to group related profiles, check which ones take up disk space, or automate a saved Camoufox profile with Python.

[Manage profiles](docs/guide.md#work-with-profiles) · [Python example](docs/guide.md#python-automation) · [Build a desktop app](docs/guide.md#build-and-package) · [Troubleshooting](docs/guide.md#troubleshooting)

**Keep profile data private.** ManyFaces stores data in `~/.antidetect/` by default. Exports can contain proxy credentials and staged cookies. Keep them out of bug reports and use sample accounts in screenshots. Only test accounts and systems you’re authorized to use.

## How to help

- **Try the quick start.** [Report a problem](https://github.com/chentaymane/ManyFaces/issues/new?template=bug_report.md) with your OS, Python version, and the first step that failed.
- **Share a test case.** [Suggest a workflow](https://github.com/chentaymane/ManyFaces/issues/new?template=workflow.md) you’d like to run across desktop and mobile.
- **Contribute a fix.** [Find an issue](https://github.com/chentaymane/ManyFaces/issues) or improve a setup step. The [contributing guide](CONTRIBUTING.md) covers tests and pull requests.
- **Spread the word.** If ManyFaces helped you, star the repo or share the [short demo](docs/demo.mp4) with someone who tests web apps. Mention the task it helped you finish.
