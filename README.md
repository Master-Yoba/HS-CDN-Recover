# HS-CDN-Recover

Download a Windows Hearthstone client from Blizzard’s CDN when Battle.net has already updated your game. The default is **37.0.0.254477**, the build tested with SoloStone. You can choose another exact US desktop version and one or more client languages.

## Quick start on Windows

1. Install [Python 3.10 or newer](https://www.python.org/downloads/windows/). The script uses the Python standard library.
2. Save [download_hearthstone.py](https://github.com/Master-Yoba/HS-CDN-Recover/raw/refs/heads/main/download_hearthstone.py) in a folder such as Downloads.
3. Open that folder in File Explorer, type `powershell` in the address bar, and press Enter. Run:

   ```powershell
   py -3 download_hearthstone.py
   ```

4. Choose languages by number or code, separated by commas, or enter `all`. For example, enter `frFR,ruRU` for French and Russian. Shared English base files are always included.
5. The tool shows the build, selected languages, file count and size. It checks the CDN, downloads the files, verifies their hashes, and prints the finished folder. In SoloStone Setup, choose **Browse** at **Your Hearthstone folder** and select that folder.

By default, the client goes in `%USERPROFILE%\HearthstoneClients\37.0.0.254477`. English alone takes about **12.3 GiB**. Allow additional space for extra languages and for SoloStone’s separate installation. If your Python installation uses the `python` command, use it in place of `py -3`.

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

Run the offline regression tests from the repository root:

```powershell
py -3 -m unittest discover -s tests -v
```

This is an unofficial community tool. The repository contains downloader code, documentation and tests. Hearthstone belongs to Blizzard Entertainment.
