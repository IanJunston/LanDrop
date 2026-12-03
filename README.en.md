# LanDrop · a folder, shared across your LAN

[中文](README.md) | [English](README.en.md)

**Turn one folder on a Windows PC into a file station for the whole LAN.**

No client to install, no cloud in between. As long as the PC is on and you are on the same Wi-Fi, any phone, tablet or someone else's laptop can read and write that folder. Two independent channels: a native SMB share you open straight from Explorer, and a zero-install web page that works in any browser.

- **Two channels, zero coupling** — if SMB is blocked by the network, the web page still works; if the web service is down, SMB keeps running
- **No third-party dependencies** — the server is pure Python standard library, the UI is a single HTML file, no build step
- **Locked down by default** — the shared area is read-only, uploads can only land in `_inbox`, delete and purge are local-only
- **The console outlives the service** — kill the web service or close the share, the console can bring them back

---

## Quick start

Requires Python 3.8+, Windows 10 / 11.

### Option 1 — full setup (recommended)

```powershell
# 1. Open PowerShell as Administrator, cd into the project
cd <project-dir>

# 2. Create the account, publish the share, open the firewall, set network to Private
.\setup.ps1 -User lan -Password yourpassword
```

```bat
:: 3. Double-click launch.bat, then hit "Start" on the web-service card
launch.bat
```

The console shows two addresses:

```
http://127.0.0.1:8080     this machine
http://<your-ip>:8080     phones / other PCs on the same Wi-Fi
```

In Explorer's address bar, type `\\<computername>\LanDrop`, user `<computername>\lan`, password as set above.

### Option 2 — web only, no SMB

```bat
start.bat
```

Open `http://127.0.0.1:8080`. No account, no share, no admin rights needed.

---

## Which channel to use

| | SMB share | Web page |
|---|---|---|
| Entry | Explorer address bar / mapped drive | any browser |
| On a phone | needs an SMB-capable file manager | nothing to install |
| Read | full directory, read/write | full directory, read-only |
| Write | add/remove directly in the share | upload into `_inbox` only |
| Requires | port 445, network profile Private | port 8080 |
| Best for | moving files between your own devices | handing one file to someone's phone |

Both channels serve **the same directory** — every file you see in the browser is right there over SMB.

---

## Layout

```
LanDrop/
├─ app/
│  ├─ server.py          HTTP service: listing, download, ZIP, upload, delete
│  └─ static/index.html  single-file UI with drag-and-drop upload
├─ docs/使用说明.md       detailed guide and troubleshooting (Chinese)
├─ LanDrop.pyw           control panel (tkinter, independent of the service)
├─ setup.ps1             first-time setup: account / share / firewall / network profile
├─ start.bat             web service only
├─ launch.bat            open the control panel
├─ fix_firewall.bat      add the inbound rule for 8080 alone
├─ config.example.json   copy to config.json and edit
├─ CHANGELOG.md
└─ LICENSE
```

Runtime artifacts — `config.json`, `shared\`, `*.log` — are git-ignored.

---

## What it actually does

**HTTP layer** (`app/server.py`, one file)

- Directory listing and downloads with HTTP Range support (video seeks work)
- Stream a whole directory as a ZIP, no temp archive on disk
- Streaming PUT uploads, written as they arrive; name collisions become `(n)`
- Every path goes through `resolve()` traversal checks — `../` cannot escape the share

**UI layer** (`app/static/index.html`, one file)

- No framework, no build, no external requests
- Drag-and-drop multi-file upload with per-file and overall progress
- Responsive, usable on a phone

**SMB layer** (built into Windows)

- `setup.ps1` creates the local account, calls `New-SmbShare`, and grants NTFS rights — both layers
- A machine accessing its own share skips credential checks, so the console keeps a persistent `Z:` mapping around to keep that path open

**Control panel** (`LanDrop.pyw`, tkinter)

- Start/stop the web service, toggle the share, edit config, change credentials
- Status probing uses the registry and `netstat` — about 50 ms per round, never freezes the UI
- Changing credentials triggers one UAC prompt, then syncs Windows credentials, the `Z:` mapping and `连共享.bat`

---

## FAQ

**Web works on the phone but SMB does not?**
Either the network profile is Public, or 445 is blocked. Running `setup.ps1` as admin fixes both.

**Explorer says "You do not have permission to access"?**
The user must be written in full: `<computername>\<account>`. A bare account name gets matched against local users first, and fails.

**The PC does not show up in Network Neighborhood?**
Expected. With SMB1 disabled the browse list is gone (`net view` returns error 6118). Use the address bar.

**How do the console and the service relate?**
They don't. The console is a separate program that can start and stop the service; the service can be down and the console still runs.

More troubleshooting in [docs/使用说明.md](docs/使用说明.md) (Chinese).

---

## License

[MIT](LICENSE) © 2026 Ian Junston
