<img src="src/media_wrapper/resources/icon.svg" width="96" align="right" alt="">

# MediaWrapper

A desktop program for Windows and Linux that makes recordings smaller, prepares
them for editing and fits them into a chat. It runs FFmpeg for you, so no
knowledge of codecs is needed. The interface is in English and Russian.

![Home screen with three recordings and the list of goals](.github/images/home.png)

## Download

Get the packages on the [Releases page](https://github.com/PhantomRunner/ffmpeg-wrapper/releases).

| System | File | How to start |
| --- | --- | --- |
| Windows 10/11 x64 | `…-setup.exe` | Installs for the current user, no administrator rights |
| Windows 10/11 x64 | `….zip` | Extract the whole folder, run `MediaWrapper.exe` |
| Linux x86-64 | `….AppImage` | `chmod +x`, then run. Needs FUSE 2 (`fuse2` on Arch) |
| Linux x86-64 | `….tar.gz` | Extract the whole folder, run `MediaWrapper` |

The packages are not signed, so Windows may show a SmartScreen warning. Compare
the file with `SHA256SUMS.txt` from the same release. See the
[list of changes](CHANGELOG.md) (in Russian).

**Updates:** the installed Windows program and the AppImage update themselves.
They ask GitHub for the latest version once a day, download it in the background,
compare its SHA-256 checksum and offer **Restart and update**. The other packages
show a link to the new version. The check can be turned off in **Settings**.

## Start here

1. Drop recordings or a folder onto the **Home** screen.
2. Choose what should be done:

   | Goal | Result |
   | --- | --- |
   | Compress for storage | HEVC video in MKV, sound copied. Uses the graphics card when it passes a test, otherwise the processor |
   | Prepare for editing | MOV with uncompressed sound for DaVinci Resolve, DNxHR for the free version on Linux, or MP4 for other editors |
   | Send in a chat | One MP4 under 10, 50, 500 MB or 2 GB. Resolution and frame rate are lowered only when the limit requires it |
   | MP4 that opens anywhere | H.264 and AAC. Suitable streams are copied without quality loss |

3. Press the button at the bottom. It shows the progress of the whole run.

Original files are never changed and existing files are never replaced. Each
result is checked with FFprobe before it gets its final name. **Cancel** removes
the unfinished copy. If a job fails, its partial file is kept for inspection.

![Finished run with the size of each result](.github/images/done.png)

**FFmpeg:** if it is not found, the Home screen offers to download it on Windows
(119 MB, compared with a fixed SHA-256 checksum) or shows the installation
command on Linux. You can also choose a folder that already contains it. The
Docker image includes it.

The home screen works with a mouse, touch or the keyboard alone (`Tab`, arrow
keys, `Enter`, `Escape`, `Delete` to remove a file). Animations follow the system
setting for reduced motion.

**Settings** (`Ctrl+,`) are divided into sections: appearance, output files,
FFmpeg, graphics card, updates and diagnostics. The list on the left shows the
current value of each, for example the version of FFmpeg or the graphics card that
passed the test. `Up` and `Down` move between sections, `Tab` enters the open one.
Another FFmpeg is checked as soon as it is chosen. A new language applies after a
restart.

The appearance is a theme (system, light, dark or black) and one of seven color palettes.
Both apply at once and are kept.

## Expert mode: detailed control of a batch

The **Expert mode** switch shows the editor, queue and results. `Alt+Home`
returns to the Home screen, which uses the same list of files.

1. In **Workspace** (`Alt+1`), import files (`Ctrl+O`) or a folder. Inspect a
   source with `Ctrl+I`. Checkboxes include files in the batch. Highlighting
   selects files for inspection. **Edit scope** controls which files receive
   changes. **Mixed** keeps per-file values until you change that field.
2. Choose Remux, Compress or Convert, select streams and configure one or more
   outputs. Use **Validate** to check the plan. **Cancel validation** prevents
   this request from adding jobs. Optional numbering resolves name collisions.
3. **Add to queue** leaves an idle queue stopped. **Start processing** queues
   ready outputs and starts processing. Blocked outputs remain in Workspace.
   Jobs retain their own settings. The application checks staged outputs with
   FFprobe before publishing them and refuses to overwrite existing files.
4. In **Queue** (`Alt+2`), follow progress, inspect commands and logs, retry
   failed jobs or stop after the current job. Under **More actions**, save
   the whole unfinished queue or just selected unfinished jobs. Queue JSON
   contains local paths. Loading it checks source sizes, modification times
   and destination conflicts again.
5. In **Results** (`Alt+3`), filter by status or filename. Choose **More
   actions → Export filtered results** for a JSON report of finished attempts.
   It includes filenames, sizes, durations, verification status and codecs.
   Full paths, commands and logs are omitted. Use a new file for each export.
   JSON documents are limited to 1 MiB.

Hardware encoding (NVENC, AMF, Quick Sync, VAAPI) depends on the selected FFmpeg
build, GPU and driver. Listed encoders are tested with short encodes at startup,
and only working ones are offered. The quality scale (CRF) is translated to each
encoder. NVENC and AMF were calibrated on real hardware; Quick Sync and VAAPI use
estimated values. Built-in expert presets use the processor by default.

The program does not include playback, timeline editing or recording.

## Run with Docker (Linux, Windows or macOS)

Install Docker Engine with the Compose plugin on Linux, or Docker Desktop using
Linux containers on Windows/macOS. From this repository's directory run:

```bash
docker compose up --build
```

Open [the application desktop](http://localhost:6080/vnc.html?autoconnect=1&resize=scale).
This runs the real Qt desktop application inside a virtual Linux desktop; noVNC
shows that desktop in your browser. It does not open a native host window.
Python, Qt and FFmpeg are installed inside the image, not on your host.
The current compatibility build targets Linux x86-64; other architectures and
Docker Desktop hosts still require native verification.

Put input files in `media/`; select `/media` in the application's file picker.
Choose `/output` for results, which appear in `output/` on your computer.
Inputs are mounted read-only; settings persist in a Docker volume. Processing
uses CPU by default. The browser port binds only to localhost and has no login.

Stop with Ctrl+C, or `docker compose down` if running detached. Wait for jobs to
finish or cancel them before stopping. Start detached with
`docker compose up --build -d`; inspect health with `docker compose ps` and logs
with `docker compose logs --tail=100 app`. Do not add `down -v` unless you intend
to delete stored application settings.

Optional: copy `.env.example` to `.env` to change the port, input/output paths, or
Linux file-owner IDs (`APP_UID`/`APP_GID`, from `id -u` / `id -g`). Rebuild after
changing IDs. Existing nonempty output directories must be writable by that user.
For development, `src/` is mounted into the container; restart the application
after editing with `docker compose restart app`.

Run the isolated test container (it does not mount your media):

```bash
docker compose --profile test run --build --rm tests
```

## Requirements for running from source

- Python **3.11 or 3.12** (3.13+ is not supported by the pinned Qt release).
- **PySide6 6.7.3**, including matching Essentials, Addons and shiboken6, installed
  automatically by pip. This pins the project's minimum Qt series instead of
  silently upgrading to a newer Qt/glibc requirement.
- FFmpeg and FFprobe: on PATH, in a directory selected in Settings, or downloaded
  from the Home screen on Windows.
- Linux: a graphical X11/Wayland session, glibc-based distribution, and Qt system
  libraries. On Debian/Ubuntu install:

```bash
sudo apt-get update
sudo apt-get install ffmpeg libegl1 libopengl0 libgl1 libdbus-1-3 libpulse0 \
  libglib2.0-0 libatomic1 libxkbcommon-x11-0 libxcb-cursor0 libxcb-icccm4 \
  libxcb-keysyms1 libxcb-shape0 libxcb-xinerama0 libxcb-randr0 \
  libxcb-render-util0 libx11-xcb1 fonts-dejavu-core
```

The portable Linux build targets Debian 11/Bullseye (glibc **2.31**) and
requires compatible system libraries. Alpine/musl is unsupported. Docker
supplies its own userspace libraries.

## Run from source
```bash
python -m venv .venv
```

Activate environment on Linux:

```bash
source .venv/bin/activate
```

On Windows PowerShell:

```powershell
.venv\Scripts\Activate.ps1
```

Install and launch:

```bash
python -m pip install -e ".[dev]"
python -m media_wrapper.main
```

Run tests:

```bash
python -m pytest -q
```

## Build and verify native packages

Run the command for your target platform in a Git clone. The first build
needs internet access. Each run creates a new directory with packages,
SHA-256 checksums, build metadata and step logs in `reports/`.

| Platform | Command | Prerequisites | Output directory |
| --- | --- | --- | --- |
| Linux x86-64 | `./build.sh` | Git and Docker | `dist/builds/linux-x86_64/` |
| Windows x64 | `.\build.cmd` | Git, Python Launcher, Python 3.11 x64, FFmpeg and FFprobe | `dist/builds/windows-x86_64/` |

Keep the full extracted folder when using a portable ZIP or tar archive.
The Linux AppImage needs FUSE 2 or the environment variable
`APPIMAGE_EXTRACT_AND_RUN=1`. The Windows installer is per-user.
The local Windows command verifies the portable package. The native CI
workflow also installs, upgrades and uninstalls the program on a clean runner.
The build tools use pinned checksums. Packages are unsigned.

For more options see [BUILD-QUICKSTART.md](BUILD-QUICKSTART.md),
`./scripts/build_appimage.sh --help` and `python scripts/build_release.py --help`.
The GitHub Actions **Tests** workflow covers Python 3.11 and 3.12 on Ubuntu and
Windows. **Native distributions** checks Windows packages and exercises Linux
packages on Debian 11 and Ubuntu 22.04.

## Publish a version

1. Change `version` in `pyproject.toml`, for example to `3.2.0`.
2. Describe it in `CHANGELOG.md` and `.github/release-notes/v3.2.0.md`.
3. Merge into `main`.

**Native distributions** then builds and checks the packages and publishes the
release with its tag. Nothing is published if a check fails or if the version
already has a release. Installed programs update to it within a day. A version
such as `3.2.0rc1` becomes a pre-release, which is not offered as an update.

Every release also gets `update.json` with the size, SHA-256 and address of each
package. Installed programs read it to find their update, so do not remove it. For
a release made by hand without this file they ask the GitHub API instead, which
answers only 60 times an hour per IP address.

## License

[MIT](LICENSE). The packages also contain Python, Qt and PySide6 under their own
licenses, which are in the `licenses` folder. FFmpeg is a separate program with
its own license and is not included.
