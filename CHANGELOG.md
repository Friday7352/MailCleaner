# Changelog

## 1.1.0

- **Updates from the app.** Settings → Updates shows when a new version is out, with its notes. **Update now** downloads it, checks it against the checksum published with the release, and installs it in the background. Mail Cleaner restarts by itself, and the dashboard reloads when it's back, so you don't need to download the installer again. You can also turn on automatic updates. This works from your phone too.
- **Stays signed in.** "Keep me signed in on this device" now lasts until you sign out, renewing itself as you use the dashboard, instead of ending after 30 days. It also works in the iPhone home-screen app and when you open the dashboard from a link, which used to sign phones out.
- **Installer:**
  - The AI model page checks your graphics card, memory and free space, recommends a model that fits, and marks models you already have.
  - The installer says whether it's updating, reinstalling or going back a version.
  - Updates keep your earlier choices for phone access, start at sign-in and the desktop shortcut.

## 1.0.0

First public release.

- **Ads go to Quarantine.** A local AI model (Ollama) reads each new email in Gmail and Hotmail / Outlook.com and moves advertising out of your inbox. One-time codes, receipts, shipping updates, bills, security alerts and mail from real people stay put. Quarantine moves to Trash after 30 days, and nothing is ever permanently deleted.
- **Your own filters, written as sentences**, such as "When an email is a bill, after it's read: move to Bills". A filter can move mail to a folder, quarantine it, mark it read, star it, or notify Discord. You can preview a filter on mail you already have, then apply it.
- **Your own email types.** Describe a kind of email in your own words and the AI tags matching mail.
- **Explains every decision in plain English.** Live check shows each email as it's checked, with what the AI decided and why.
- **Read and organize your mail.** Browse your real Gmail and Hotmail folders, then move, flag, delete or bulk-select emails. Remote images stay blocked until you load them.
- **Home page.** Shows the health of the AI and each mailbox, today's and this week's numbers, a 14-day chart and the latest emails moved.
- **Problems you can fix in one click.** The status at the top says what's wrong, like Ollama not running or a mailbox that needs to sign in again, and Home has the button to fix it.
- **Phone, tablet and foldable layouts.**
  - Phones get tabs at the bottom, and you can add the dashboard to the home screen like an app.
  - On iPhone Duo and small tablets, the list and the open email sit side by side.
  - Every iPhone size works upright or sideways.
- **Open it on your phone** by scanning a QR code in Settings.
- **Safe by default.** New mailboxes start in dry run, which shows what would happen. Only confident verdicts are acted on, and errors leave mail where it is.
- **Backup & restore** your filters, email types, allowlist and settings. Passwords are never included.
- **Weekly report email**, Discord notifications, a Logs page, and a tray icon with pause, check now and a GPU on/off switch.
- **One-click Windows installer.** It sets up Python, Ollama and the AI model, with an optional checkbox to let your phone and other computers on your network open the dashboard. It also has a clean uninstall.
  - **AI model page:** checks your graphics card, memory and free space, recommends a model that fits, marks models you already have as downloaded, and greys out any that won't fit.
  - **Recognizes an installed copy:** says whether it's updating, reinstalling or going back a version, and keeps your settings. It also imports a setup from the earlier command-line version.
- **Private.** The AI runs on your PC, passwords are encrypted with Windows DPAPI, and the dashboard is password-protected.
