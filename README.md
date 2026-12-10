# Mail Cleaner

**A private AI junk-mail cleaner for Gmail and Hotmail that runs on your own Windows PC.**

Unsubscribing doesn't work when every company sells your address to the next one. Mail Cleaner reads each new email with a local AI model ([Ollama](https://ollama.com)) and moves the ads out of your inbox. It keeps the mail you actually need: one-time codes, receipts, shipping updates, bills, security alerts and mail from real people. Your email never leaves your computer, and there's nothing to pay for.

![Home page](docs/screenshots/home-light.png)

## What it does

- **Quarantines ads.** Advertising mail moves to a `Quarantine` folder (a label in Gmail). After 30 days it goes to Trash. Nothing is ever permanently deleted.
- **Runs your own filters, written as sentences.** For example: "When an email is a bill, after it's read: move to Bills." Filters can also mark mail as read, star it, or post to Discord. You can apply a filter to mail you already have, and preview what it will do first.
- **Learns your own email types.** Describe a kind of email in your own words, like "about my rental property", and the AI tags matching mail.
- **Shows what the AI decided, and why.** Every email gets one plain-English line, for example "Looks like a bill (very sure, 95%). Waiting in your inbox: your 'Bills' filter files it after you read it." **Live check** shows this happening as each email is checked.
- **Lets you read and organize your mail.** Browse your real Gmail and Hotmail folders, then move, flag, delete or bulk-select emails. Remote images stay blocked until you choose to load them.
- **Works on your phone.** It has a phone layout with tabs at the bottom. Add it to your iPhone home screen and it opens like an app. On a foldable like iPhone Duo, opening the phone puts the list and the email side by side.
- **Tells you when something's wrong,** like Ollama not running or a mailbox that needs to sign in again, with a button to fix it.
- **Sends a weekly report** to your inbox, and can post Discord notifications.

**Safety first:** new mailboxes start in **dry run**, which shows what *would* happen and moves nothing. Only confident ad verdicts are acted on (85% by default). If anything goes wrong, the email is simply left where it is.

| Read your mail, see each verdict | Filters in plain sentences |
|---|---|
| ![Mail](docs/screenshots/mail.png) | ![Filters](docs/screenshots/filters.png) |

| On your phone |
|---|
| ![Phone](docs/screenshots/phone.png) |

## Install

You need **64-bit Windows 10 or 11**, an internet connection for setup, and 1 to 10 GB of disk space, depending on the AI model you pick. An NVIDIA or AMD GPU makes it much faster, but the CPU works too.

1. Download **`Mail Cleaner Setup x.y.z.exe`** from the [latest release](../../releases/latest) and run it.
   - The installer isn't code-signed, so Windows SmartScreen may say "Windows protected your PC". Click **More info**, then **Run anyway**.
2. **Welcome:** if Mail Cleaner is already installed, Setup says so and whether this is an update, a reinstall or an older version. Updating keeps all your settings.
3. **AI model:** Setup checks your graphics card, memory and free disk space, and lists the models you could use:

   | Model | Download | Best for |
   |---|---|---|
   | qwen2.5:1.5b | 1 GB | Older PCs; fastest, least accurate |
   | qwen2.5:3b | 1.9 GB | PCs without a gaming graphics card |
   | qwen2.5:7b | 4.7 GB | Graphics cards with 6 GB or more (the default) |
   | qwen2.5:14b | 9 GB | Graphics cards with 12 GB or more; most accurate |

   The best fit is marked **Recommended**. Models already on your PC are marked **Downloaded**, so they need no download, and any model that won't fit on your disk is greyed out. You can also skip this and pick a model later in **Settings → AI**.
4. Choose your options:

   | Option | What it does |
   |---|---|
   | Mail Cleaner (required) | Installs the app. It uses Python 3.11+ if you have it, and installs Python 3.12 with winget if you don't |
   | Desktop shortcut | Adds a desktop icon |
   | Start when I sign in | Starts it in the tray whenever you sign in to Windows |
   | **Phone and other computers on my network** | Opens port 8765 in Windows Firewall, private networks only, so your phone and other PCs can open the dashboard. Untick it to allow only this PC |
   | Install Ollama if it's missing | Installs Ollama with winget (shown as already installed if you have it) |

5. Click **Finish**. An envelope icon appears by the clock, and the dashboard opens and asks you to choose a password.
6. Add a mailbox under **Manage mailboxes → Add mailbox**:
   - **Gmail:** your address plus an [app password](https://myaccount.google.com/apppasswords). This needs 2-Step Verification turned on.
   - **Hotmail / Outlook.com:** the client ID of a free Azure app registration. The dashboard walks you through creating one, then shows a Microsoft sign-in code.

**Updating:** from version 1.1.0 on, open **Settings → Updates** and click **Update now**, or turn on automatic updates. Mail Cleaner downloads the new version from this page's Releases, checks it against the published checksum, installs it, and restarts by itself. You can also run a new installer over the old one. Either way, your mailboxes, passwords, filters, settings and history are kept.

### Open it on your phone

Your phone has to be on the same Wi-Fi as the PC.

1. On the PC, open **Settings → Phone and other computers** and scan the QR code with your phone's camera. You can also type the address it shows, like `http://192.168.1.20:8765`.
2. **iPhone:** tap **Share → Add to Home Screen**. **Android:** in Chrome's menu, tap **Add to Home screen**.

If your phone can't connect, Windows may be treating your network as *Public*. Go to **Settings → Network & internet**, select your connection, and set **Network profile type** to **Private**.

## Everyday use

- **Tray icon** (right-click): pause/resume, check now, GPU on/off, free GPU memory, open the dashboard, start at sign-in, quit. Green = running, grey = paused, amber = CPU only, red = needs attention.
- **Home:** is everything working? It shows today's numbers, a 14-day chart and the latest emails moved.
- **Quarantine:** if something was moved by mistake, choose **Not junk, keep sender** or **Keep whole domain**. Dragging an email back to your inbox in Gmail or Outlook also tells Mail Cleaner to keep that sender.
- **Manage mailboxes:** switch a mailbox from dry run to live, test the connection, or sign in again.
- **Settings:** AI model, GPU, confidence level, how often to check, how long to keep Quarantine, weekly report, Discord, phone access, **backup & restore**, and password.
- **Logs:** live technical log, with a "Problems only" filter.

## Privacy

- The AI runs on your PC through Ollama. Email content is never sent anywhere else, and it isn't stored either; only the sender, subject and the verdict are kept, for the history pages.
- Passwords and sign-in tokens are encrypted with Windows DPAPI for your Windows account (`secrets.bin`).
- The dashboard needs a password. If you untick "Phone and other computers" in the installer, it only listens on the PC itself. With it ticked, the firewall rule allows private network addresses only, never the internet.
- Backups contain your settings and filters, never passwords or sign-ins.

## Uninstall

Go to **Windows Settings → Apps → Mail Cleaner → Uninstall**.

- If any mail is still in Quarantine, it offers to open Mail Cleaner first so you can **Release all**.
- It then asks whether to keep your settings, and removes the firewall rule.
- It never touches your mailboxes, Python or Ollama.

## Troubleshooting

- **"Can't reach the AI":** start Ollama; its llama icon should be by the clock. **Settings → Check the AI** runs a test. Nothing is moved while the AI is down, and emails are retried.
- **A mailbox "needs to sign in again":** click the button on Home. For Gmail, make a new app password if you changed your Google password.
- **Forgot the dashboard password:** on the PC, run
  `"C:\Program Files\Mail Cleaner\.venv\Scripts\python.exe" -m mailcleaner set-password`

| What | Where |
|---|---|
| App and its Python environment | `C:\Program Files\Mail Cleaner` |
| Settings, history, logs, encrypted passwords | `C:\ProgramData\Mail Cleaner` |

## Development

Python 3.11+. The tests use fakes for Gmail, Outlook and Ollama, so they don't need a mail account or a GPU.

```bash
pip install -r requirements.txt pytest httpx pyflakes
python -m pytest                  # 150+ tests
python -m mailcleaner serve       # dashboard + checking without the tray (data in ./data)
bash installer/build.sh           # builds dist/Mail Cleaner Setup <version>.exe (needs NSIS: apt install nsis)
```

How the code is laid out:

| Path | What's in it |
|---|---|
| `mailcleaner/engine.py` | Checking a mailbox: classify, apply filters, move |
| `mailcleaner/classifier.py` | The Ollama prompt and JSON-schema answer |
| `mailcleaner/rules.py` | Filters ("When an email is …") |
| `mailcleaner/providers/` | Gmail (IMAP) and Outlook (Microsoft Graph) |
| `mailcleaner/service.py` | The background loop, status, health |
| `mailcleaner/web/` | FastAPI server and the single-page dashboard (plain JS, no build step) |
| `installer/` | NSIS installer and its PowerShell helper |

### Releasing

1. Change the version in `pyproject.toml`, `mailcleaner/service.py` (`VERSION`) and `installer/MailCleaner.nsi`.
2. Add the notes to `CHANGELOG.md` and to `mailcleaner/about.py`. The second is the "What's new" box; a test checks it's there.
3. Commit, then tag and push:
   ```bash
   git tag v1.1.0
   git push origin main --tags
   ```
   GitHub Actions runs the tests, builds the installer and publishes it as a Release with the changelog notes and a `SHA256SUMS.txt`. Installed copies see the new version in **Settings → Updates** within a day.

## License

[MIT](LICENSE)
