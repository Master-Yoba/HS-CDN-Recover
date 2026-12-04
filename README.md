# HS-CDN-Recover

English · [Русский](README.ru.md)

Download a Windows or macOS Hearthstone client from Blizzard’s CDN when Battle.net has already updated your game. The default is **37.0.0.254477**, the build tested with SoloStone. You can choose another exact US desktop version and one or more client languages.

## Windows desktop launcher (x64)

1. Sign in to GitHub and open a successful **Windows desktop downloader** run under **Actions**, or follow the check from the pull request. Under **Artifacts**, download **HS-CDN-Recover-windows-x64**. Extract GitHub’s artifact and open `HS-CDN-Recover.exe`. The executable includes Python and Tk.
2. Choose the interface language (English, Русский or 简体中文). The default Windows client is **37.0.0.254477**. The dropdown keeps this version even when BlizzTrack is offline. **Load more versions** reads another page of US desktop history.
3. Select the game languages you want. English base files are included. **Check availability** probes Blizzard’s CDN for this version and language selection without writing a client. Historical catalog entries can be unavailable, and a network or catalog failure can leave availability undetermined.
4. Choose an empty **Download folder**, or select the folder for a previous download of this build. Optionally choose an existing installation under **Reuse files from**. Click **Download**. The launcher checks availability again and verifies files. **Cancel** waits for active operations. Use the same folder to resume. **Show details** opens the downloader log.

The client is written directly into the chosen folder. Once the launcher reports that verification is complete, select that folder in SoloStone Setup.

## Quick start with PowerShell on Windows

Save [download_hearthstone.ps1](https://github.com/Master-Yoba/HS-CDN-Recover/raw/refs/heads/main/download_hearthstone.ps1). Open its folder in File Explorer, type `powershell` in the address bar and press Enter. The script runs with Windows PowerShell 5.0 or later, including PowerShell 7 on Windows, using the built-in .NET libraries.

```powershell
.\download_hearthstone.ps1
```

Choose one or more language numbers or codes, or enter `all`. English base files are included. After verification, point SoloStone Setup to the printed folder. The default destination is `%USERPROFILE%\HearthstoneClients\37.0.0.254477`. English alone takes about **12.3 GiB**, plus space for SoloStone's own copy.

To check another version without saving a client, or choose a destination and reuse an existing installation:

```powershell
.\download_hearthstone.ps1 -Version 36.6.0.253216 -Languages enUS,frFR -Check
.\download_hearthstone.ps1 -OutputFolder 'D:\HearthstoneClients\37.0.0.254477' -Languages enUS,frFR -Reuse 'D:\Games\Hearthstone'
```

Use `-List` to print the selected files or `-Jobs 4` to reduce concurrency. Repeat the command with the same destination to resume or add languages. Both tools share a destination marker and verify files before reusing them.

If Windows marks the downloaded script as blocked, review it and use `Unblock-File -LiteralPath .\download_hearthstone.ps1`. If your organization disables local scripts, use the Python version below.

## Quick start with Python on Windows

1. Install [Python 3.10 or newer](https://www.python.org/downloads/windows/). The script uses the Python standard library.
2. Save [download_hearthstone.py](https://github.com/Master-Yoba/HS-CDN-Recover/raw/refs/heads/main/download_hearthstone.py) in a folder such as Downloads.
3. Open that folder in File Explorer, type `powershell` in the address bar, and press Enter. Run:

   ```powershell
   py -3 download_hearthstone.py
   ```

4. Choose languages by number or code, separated by commas, or enter `all`. For example, enter `frFR,ruRU` for French and Russian. Shared English base files are always included.
5. The tool shows the build, selected languages, file count and size. It checks the CDN, downloads the files, verifies their hashes, and prints the finished folder. In SoloStone Setup, choose **Browse** at **Your Hearthstone folder** and select that folder.

By default, the client goes in `%USERPROFILE%\HearthstoneClients\37.0.0.254477`. English alone takes about **12.3 GiB**. Allow additional space for extra languages and for SoloStone’s separate installation. If your Python installation uses the `python` command, use it in place of `py -3`.

## Quick start on macOS (Apple Silicon)

Save [download_hearthstone.py](https://github.com/Master-Yoba/HS-CDN-Recover/raw/refs/heads/main/download_hearthstone.py) to Downloads. Use [Python 3.10 or later for macOS](https://www.python.org/downloads/macos/). In Terminal, run:

```sh
cd ~/Downloads
python3 download_hearthstone.py
```

On a Mac, the script selects Blizzard’s macOS manifest automatically. Choose your languages when prompted. The default destination is `~/HearthstoneClients/macos/37.0.0.254477/`. English takes about **12.4 GiB**. Keep `Hearthstone.app` alongside the downloaded `Data`, `Strings` and helper folders. The app executable and Unity runtime in the pinned build both contain native ARM64 and Intel x86-64 code.

To check the English and Russian download without saving a client, run:

```sh
python3 download_hearthstone.py --languages enUS,ruRU --check
```

The Python options below also work for macOS. To explicitly select a platform, use `--platform macos` or `--platform windows`. Use a separate output folder for each platform. The SoloStone Setup instructions apply to the Windows client.

## Check availability before downloading

```powershell
py -3 download_hearthstone.py --version 36.6.0.253216 --languages enUS,frFR --check
```

Use the full desktop version, including any hotfix suffix. The pinned version has built-in configuration hashes. For overrides the tool looks up the exact US desktop release in [BlizzTrack](https://blizztrack.com/view/hsb). Client files come from Blizzard. Other versions may be untested with SoloStone.

`--check` reads metadata, checks the archives covering the selected files, and probes individual files stored outside those archives. It writes no client files. **Available** means the check found reachable sources for the selection. The downloader verifies the full contents when it fetches them. Omit `--check` to download.

## Choose a folder, resume, or add languages

```powershell
py -3 download_hearthstone.py "D:\HearthstoneClients\37.0.0.254477" --languages enUS,frFR
```

Choose an empty destination for the first run. After an interruption, repeat the same command. Completed files are verified and reused. To add languages, repeat the command with the same version and folder and select the additional languages. Existing languages stay in the folder.

If you already have another Hearthstone installation, you can reuse matching files to reduce the download. The source folder is read only:

```powershell
py -3 download_hearthstone.py "D:\HearthstoneClients\37.0.0.254477" --languages enUS --reuse "D:\Games\Hearthstone"
```

Use `--list` to print the selected manifest paths and sizes, `--jobs 4` to reduce concurrency (default 8), or `--help` for all options.

## Troubleshooting

| Message or symptom | What to do |
| --- | --- |
| **Download unavailable** | The required metadata or a selected file was missing on the checked CDN routes. Recheck the version or try another build. Blizzard can remove older objects independently. |
| **Availability undetermined** | Read the detail. For a network or catalog error, retry later. For a version lookup miss, check the exact full version. An incomplete historical index can also prevent the tool from locating a file. |
| **Choose an empty output folder** | Choose a new folder for this build, or the folder previously created by this downloader for the same build. Use `--reuse` to read from a Battle.net installation. |
| **Insufficient space**, interrupted transfer, or hash mismatch | Free space if needed, then rerun the same command. The tool only moves a new file into place after verification. |

## Development

To build the launcher locally, use x64 Python 3.14.10 with Tcl/Tk on Windows. From the repository root in PowerShell:

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python -m pip install --only-binary=:all: --require-hashes -r requirements-windows-build.txt
.\.venv\Scripts\python -m PyInstaller --clean --noconfirm --onefile --windowed --name HS-CDN-Recover desktop_launcher.py
(Start-Process .\dist\HS-CDN-Recover.exe -ArgumentList '--smoke-test' -Wait -PassThru).ExitCode
```

A successful offline smoke test exits with code 0. The Windows workflow runs on pull requests and supports manual dispatch. It tests, builds, smoke-tests the packaged GUI, and retains the executable artifact for 14 days.

Run the offline regression tests from the repository root:

```powershell
py -3 -m unittest discover -s tests -v
```

To test the PowerShell version against the live pinned build, run `.\tests\live-powershell.ps1`. This checks the selected CDN routes and verifies two small files, including resume and repair. It cleans up the temporary files afterward.

This is an unofficial community tool. The repository contains downloader code, documentation and tests. Hearthstone belongs to Blizzard Entertainment.
