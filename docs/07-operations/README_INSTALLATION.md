# Installation: setting up the lab PCs

**Status:** Implemented. The Linux build was tested end to end on one PC: installer, setup screen, 3 towns and the monitoring station from the setup files, and the towns going online. The Windows installer is built by `scripts/package.ps1`. Its installer script compiles, but it has **not yet been run on a real Windows PC**: do step 8 on the first PC before you install the rest.

## 1. What you get

Every lab PC installs the **same installer**, `MAS-Lab-Setup-<version>.exe`. The installer contains everything: the app, the town simulation and the monitoring service. The lab PCs need **no** Python, Node.js, Git or command line.

Each PC also gets one small **setup file** (a few KB, for example `town-b.maslab`). It tells the PC which town it is, where the other PCs are, and holds the PC's private signing key. The key can't go inside the installer, because the installer is the same for every PC and each town must have its own key. The towns use these keys to sign everything they send, so nobody else on the network can pretend to be a town.

```text
  Monitoring PC (192.168.1.10)                   carried on a USB stick, once
  ┌──────────────────────────────┐   town-a.maslab ──► Town A PC (192.168.1.11)
  │ MAS Lab: monitoring station  │   town-b.maslab ──► Town B PC (192.168.1.12)
  │ "Create the lab" makes the   │   town-c.maslab ──► Town C PC (192.168.1.13)
  │  setup files                 │
  └──────────────▲───────────────┘
                 │ events (one way, asynchronous: queued while the link is down)
     Town A ◄────┼────► Town B ◄────► Town C        towns talk peer to peer
```

What each PC does after setup, with no more typing:

| PC | Screen | Runs in the background |
|---|---|---|
| Town PC (×3) | Its town, full screen (pixel view; Esc leaves full screen) | The town simulation; links to the other towns; sends events to the monitoring PC |
| Monitoring PC | The observer station dashboard (society, patterns, predictions, towns) | The monitoring service, which receives and stores every town's events |

## 2. Before you start

| You need | Notes |
|---|---|
| 4 PCs: 3 town PCs + 1 monitoring PC | Windows 10 or 11, 64-bit (Linux works too, §9.1). Any recent PC runs the default (rule-based) agents; a GPU is needed only for LLM agents (§13). |
| One network | All four PCs on the same router or switch (wired is best). The internet is not needed. |
| A fixed IP address per PC | §4. Otherwise the towns can't find each other after a reboot. |
| A USB stick | To carry the installer and the setup files. |
| Administrator rights, once | The installer adds a firewall rule (§5). |
| A build PC, once | Any Windows PC with Python and Node.js (§3), or GitHub Actions. Not one of the lab PCs. |

## 3. Step 1: Build the installer (once)

You don't need to do this if someone already gave you `MAS-Lab-Setup-<version>.exe`.

**Option A: on a Windows PC**
1. Install [Python 3.11 or 3.12](https://www.python.org/downloads/windows/) (tick "Add python.exe to PATH"), [Node.js 20 LTS](https://nodejs.org/) and [Git](https://git-scm.com/download/win).
2. Open **PowerShell** and run:
   ```powershell
   git clone https://github.com/RamBelitkar/MAS_for_Emergent_Behaviour.git
   cd MAS_for_Emergent_Behaviour
   powershell -ExecutionPolicy Bypass -File scripts\package.ps1
   ```
3. After about 5–10 minutes the installer is at `build\installer\MAS-Lab-Setup-0.1.0.exe` (about 120 MB). Copy it to the USB stick.

**Option B: on GitHub, no Windows PC needed.** Push the repository, open **Actions → package-windows → Run workflow**, and download `MAS-Lab-Setup` from the finished run.

A PyInstaller build only runs on the system it was built on, so the Windows installer must be built on Windows (or by GitHub Actions). See §9.1 for Linux.

## 4. Step 2: Give each PC a fixed address

1. On each PC, open **Command Prompt** and type `ipconfig`. Note the **IPv4 Address** of the network adapter you use (for example `192.168.1.12`).
2. Make the address permanent. The easiest way is **DHCP reservation** in the router's admin page ("Address reservation", "Static lease"): reserve the address you noted for that PC.
3. Write the addresses down:

   | PC | Address (example) |
   |---|---|
   | Monitoring PC | 192.168.1.10 |
   | Town A | 192.168.1.11 |
   | Town B | 192.168.1.12 |
   | Town C | 192.168.1.13 |

## 5. Step 3: Install on all four PCs

On **every** PC, including the monitoring PC:

1. Copy `MAS-Lab-Setup-<version>.exe` from the USB stick and double-click it.
2. The installer is not code-signed, so Windows may show **"Windows protected your PC"**. Click **More info → Run anyway**.
3. Accept the administrator prompt. Keep the default folder and click **Install**.
   - The installer adds one Windows Firewall rule, **"MAS Lab"**: incoming connections to the MAS program from the local network only. You don't need to change the firewall yourself.
   - It creates a desktop shortcut, **MAS Lab**.
4. The app opens on the **"Set up this PC"** screen. On the town PCs, leave it open there for now.

   ![Set up this PC](../06-desktop/screenshots/20-setup-choose.png)

## 6. Step 4: Set up the monitoring PC

On the monitoring PC, in the "Set up this PC" screen:

1. Click **Create the lab…**.
2. Type the address of each town PC (from §4). Leave a row empty if you use fewer towns. **This PC (monitoring)** is filled in with this PC's address; check it is the right one.
   ![Create the lab](../06-desktop/screenshots/21-setup-create-lab.png)

3. Click **Create setup files**. The screen lists the files:
   `town-a.maslab`, `town-b.maslab`, `town-c.maslab`.
4. Click **Open the folder** and copy the three files to the USB stick.
   ![Setup files made](../06-desktop/screenshots/22-setup-files.png)

5. Click **Start the monitoring station**. The app restarts and shows the observer dashboard, which says "Waiting for a town to connect…" until the towns are set up.

   ![Monitoring station before the towns connect](../06-desktop/screenshots/23-monitoring-station-waiting.png)

> The setup files hold private keys. Carry them on the USB stick only: never by e-mail, chat or a shared drive. Delete them from the USB stick after step 5. The monitoring PC keeps a copy in its data folder (`setup-files`); keep that folder only as long as you may need to replace a broken town PC (§10), then delete it.

## 7. Step 5: Set up each town PC

On **each** town PC:

1. Plug in the USB stick. In the "Set up this PC" screen, click **Import setup file…**.
2. Choose **this PC's** file: `town-a.maslab` on Town A, `town-b.maslab` on Town B, and so on.
3. The app restarts and shows its town **full screen**. At the top, a strip shows the connection to the other towns and to the monitoring PC.
4. Delete the setup file from the USB stick when all PCs are done.

**Start order doesn't matter.** A new run waits up to 10 minutes at tick 0 (strip: "Waiting for … to start") until all three towns are connected, then all start together. If a town is still missing after 10 minutes, the others start anyway and it catches up when it joins.

## 8. Step 6: Check that everything works

| Where | What you should see |
|---|---|
| Each town PC, top strip | **Online: connected to Town … and the observer** (green). Each peer shows its tick. |
| Monitoring PC, top bar | **Towns 3/3 linked**; *Events* goes up every second |
| Monitoring PC → Towns tab | One row per town with its tick and last contact |

If the strip stays orange ("… not reachable" or "Offline since tick …"), see §12.

## 9. Daily use

- **Switching on:** after setup, the app **starts by itself when the user logs in** (Windows), and each PC goes straight back to its town or the monitoring dashboard. A run that was going on **continues from where it stopped**.
- **Closing the window** doesn't stop anything. The town (or monitoring service) keeps running and the **MAS Lab tray icon** stays. Click the icon to open the window again.
- **Tray menu (right-click the icon):**

  | Item | What it does |
  |---|---|
  | Open | Shows the window |
  | Quit (town keeps running) | Closes the app; the town keeps simulating |
  | Stop the town and quit | Saves a checkpoint, stops the town and closes the app |
  | Open the data folder | Opens the folder with configs, keys, databases and logs (§11) |
  | Import a new setup file… | Replaces this PC's setup (for example after "Create the lab" was done again) |
  | Set up this PC again… | Back to the setup screen; the old setup and data are kept (renamed `…-before-<date>`) |

- **Town controls:** Pause, Resume and Stop are in the town's top bar. Use **Dashboard** for the detailed view (timeline, interactions, economy, relationships…) and **Town** for the pixel town.

### 9.1 Linux PCs

Build with `scripts/package.sh` on a Linux PC. It writes `build/installer/MAS-Lab-<version>.AppImage`. On each Linux PC: copy the AppImage, make it executable (`chmod +x MAS-Lab-*.AppImage`), run it, then follow steps 4–6. On Linux the firewall isn't changed for you. Allow TCP 8201 (town PCs) and 8301 (monitoring PC) from the LAN, for example `sudo firewall-cmd --add-port=8201/tcp --permanent && sudo firewall-cmd --reload`. Login auto-start is not set on Linux: add the AppImage to the desktop's "Startup applications".

## 10. When the network or a PC fails (asynchronous by design)

Every town is a complete simulation on its own PC. The network only carries what towns send each other and the copies of events sent to the monitoring PC, and every message waits in a queue on disk until it is acknowledged.

| What happens | What the system does | What you do |
|---|---|---|
| A town PC loses the network | Its town **keeps running**. The strip turns orange: "Offline since tick N: this town keeps running on its own", and each peer shows how many messages are queued. Messages to other towns and events for the monitoring PC wait in the queue. | Nothing. When the cable or Wi-Fi is back, the queue is sent and the town catches up (strip: "Catching up with the other towns", then green "Online"). |
| The monitoring PC is off or restarting | The towns keep running and keep their events. | Nothing. When the monitoring PC starts again, each town resends everything since the last acknowledged event, with no gaps or duplicates. |
| A town PC crashes, reboots or loses power | The other towns keep running. | Switch it on and log in. The app starts by itself and the town resumes from its last checkpoint and catches up. |
| The town program itself crashes | The app restarts it automatically (up to 10 times an hour) and it resumes from its checkpoint. | Nothing. If the banner says it gave up, see §12. |
| A whole PC has to be replaced | — | Install the app on the new PC with the **same address**, and import the same setup file (from the monitoring PC's `setup-files` folder, §6). The new PC starts the town's database afresh; to continue the old town, copy `data\lab\town-x.sqlite` from the old PC's data folder (§11) first. |

Details: [README_FAULT_TOLERANCE](../04-network/README_FAULT_TOLERANCE.md), [README_DISTRIBUTED_ARCHITECTURE](../04-network/README_DISTRIBUTED_ARCHITECTURE.md) §3.

## 11. Where things are stored

| What | Windows | Linux |
|---|---|---|
| Data folder (configs, keys, databases) | `%APPDATA%\MAS Lab\lab` | `~/.config/MAS Lab/lab` |
| Town database | `…\lab\data\lab\town-x.sqlite` | same, with `/` |
| Monitoring database | `…\lab\prototype\data\lab-observer.sqlite` | same, with `/` |
| Town service log | `%APPDATA%\MAS Lab\logs\town-service.log` | `~/.config/MAS Lab/logs/town-service.log` |
| Monitoring service log | `…\lab\logs\observer.log` | same, with `/` |
| Setup files made on the monitoring PC | `…\lab\setup-files\` | same, with `/` |
| Program | `C:\Program Files\MAS Lab` | wherever the AppImage is |

To keep a run's data for analysis, copy the monitoring database. It holds every town's events. The town databases are only needed to replay a single town. Uninstalling the app keeps the data folder; delete it by hand if you want.

### Ports

| Port | On | Open to | Used for |
|---|---|---|---|
| TCP 8201 | town PCs | the LAN (firewall rule) | town-to-town links |
| TCP 8301 | monitoring PC | the LAN (firewall rule) | towns push their events |
| TCP 8101 | town PCs | this PC only (127.0.0.1) | the window talks to the town |
| TCP 8302 | monitoring PC | this PC only (127.0.0.1) | the dashboard |

## 12. Troubleshooting

| Symptom | Cause and fix |
|---|---|
| "Windows protected your PC" | The installer isn't code-signed: **More info → Run anyway**. |
| Town strip says one town is **not reachable** | That PC is off, the app isn't running there, or its address changed. Check `ipconfig` on that PC against §4. If the address changed, either reserve the old one in the router, or set up the lab again (§9: Set up this PC again… on the monitoring PC, then Import a new setup file… on each town). |
| **Offline** (no links at all), although the PCs can ping each other | Firewall. Check that the rule **"MAS Lab"** exists in *Windows Defender Firewall → Advanced settings → Inbound Rules*. Third-party antivirus may need the same exception for `C:\Program Files\MAS Lab\resources\mas-node\mas-node.exe`. Test with `Test-NetConnection 192.168.1.12 -Port 8201` in PowerShell. |
| Monitoring PC shows **0/3 linked** | The monitoring PC's address in the setup files is wrong or changed: create the lab again with the right address. Check that port 8301 is reachable from a town PC (`Test-NetConnection 192.168.1.10 -Port 8301`). |
| "This PC's setup could not be read" | The data folder was changed by hand or the setup file belongs to another lab. Use the tray menu: **Import a new setup file…** |
| "Waiting for … to start" for 10 minutes | A town isn't set up or can't be reached. The others start after 10 minutes; the missing one catches up later. |
| The town banner says the service crashed 10 times | Open `town-service.log` (§11) and send it to the developer. |
| A town starts a new run instead of continuing | A different lab was imported (new run id): the old databases are in `data\lab-before-<date>`. |

## 13. Optional: LLM agents

The installed lab runs the default rule-based ("mock") agents, so it works on any PC. To give the agents an open-weight LLM, install [Ollama](https://ollama.com/) on each town PC and pull the model (`ollama pull qwen3:4b` for 6 GB GPUs, `qwen3:8b` for 12 GB or more). Selecting the LLM town configuration (`configs/towns/town-a-llm.yaml`) is **not in the setup screen yet**: for now, make the lab with `python -m mas.lab init --template town-a=configs/towns/town-a-llm.yaml … --pack <folder>` on a developer PC, and import those setup files. See [README_DEPLOYMENT](README_DEPLOYMENT.md) §4 and [README_OPEN_MODELS](../02-agents/README_OPEN_MODELS.md).

## 14. For developers: how the package is built

| Piece | File | Notes |
|---|---|---|
| `mas-node`, the frozen Python side | `packaging/mas_node.py`, `packaging/mas-node.spec` | One PyInstaller folder with `mas`, the observer (`prototype/observer`) and the observer dashboard build. Sub-commands: `town`, `observer`, `lab`, `keys` (the same as `python -m mas.town`, …). |
| Desktop app, lab mode | `apps/desktop/electron/lab.ts`, `main.ts` | Lab mode is on in the installed app, or with `--lab` from source. The PC's role comes from `mas-node lab whoami` in the data folder. If there is none, the window shows the setup screen (`renderer/src/features/setup/Setup.tsx`). A town runs the town service as before; the monitoring PC supervises the observer and shows its dashboard. |
| Setup files | `mas/lab/setup.py` (`pack`, `install`, `role_info`) | A `.maslab` file is a zip of the `mas.lab init` bundle. On install, paths are checked (no `..`, no absolute paths, at most 5 MB). Installing a *different* lab moves `data/lab` aside. |
| Installer | `apps/desktop/package.json` (`build`), `apps/desktop/packaging/installer.nsh` | electron-builder NSIS (per-machine, firewall rule) and AppImage. `extraResources`: `mas-node/` and `seed/` (the default `configs/` and `prototype/configs/`, copied into the data folder on first start, never overwritten). |
| Build scripts | `scripts/package.ps1`, `scripts/package.sh`, `.github/workflows/package-windows.yml` | — |

Try lab mode from source without packaging:
```bash
cd apps/desktop && npm run build && npx electron . --lab --lab-home /tmp/mas-lab-a
```

Acceptance: a fresh PC goes from the installer to a running, linked town with only "Import setup file…"; the monitoring PC goes from the installer to a dashboard receiving three towns with only "Create the lab…". The lab tests in `tests/unit/lab/test_lab.py` cover setup files, unsafe archives and moving an old lab aside.

## 15. Open questions

- Code-sign the Windows installer, so SmartScreen doesn't warn.
- Choose the agent type (rule-based or LLM) in the setup screen.
- Automatic updates of the app on all PCs (today: install the new version over the old one; data and setup are kept).
