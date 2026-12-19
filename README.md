# MediaWrapper 2.0.0

A PySide6 desktop workbench for remuxing, compressing and converting media with
FFmpeg on Windows and Linux x86-64. This is a release candidate. See the
[release notes and audit](RELEASE-2.0.0.md) and [build guide](BUILD-QUICKSTART.md).

## Process a batch

1. Install **FFmpeg and FFprobe** on the host. Put both on PATH or choose
   their directory in **Settings** (`Ctrl+,`). The Docker image includes both.
2. In **Workspace** (`Alt+1`), import files (`Ctrl+O`) or a folder. Inspect a
   source with `Ctrl+I`. Checkboxes include files in the batch. Highlighting
   selects files for inspection. **Edit scope** controls which files receive
   changes. **Mixed** keeps per-file values until you change that field.
3. Choose Remux, Compress or Convert, select streams and configure one or more
   outputs. Use **Validate** to check the plan. **Cancel validation** prevents
   this request from adding jobs. Optional numbering resolves name collisions.
4. **Add to queue** leaves an idle queue stopped. **Start processing** queues
   ready outputs and starts processing. Blocked outputs remain in Workspace.
   Jobs retain their own settings. The application checks staged outputs with
   FFprobe before publishing them and refuses to overwrite existing files.
5. In **Queue** (`Alt+2`), follow progress, inspect commands and logs, retry
   failed jobs or stop after the current job. Under **More actions**, save
   the whole unfinished queue or just selected unfinished jobs. Queue JSON
   contains local paths. Loading it checks source sizes, modification times
   and destination conflicts again.
6. In **Results** (`Alt+3`), filter by status or filename. Choose **More
   actions → Export filtered results** for a JSON report of finished attempts.
   It includes filenames, sizes, durations, verification status and codecs.
   Full paths, commands and logs are omitted. Use a new file for each export.
   JSON documents are limited to 1 MiB.

Hardware encoding depends on the selected FFmpeg build, GPU and driver.
Use Settings to test device support. The workbench does not include playback,
timeline editing or recording.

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
- FFmpeg and FFprobe on PATH, or both in a directory selected in Settings.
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
packages on Debian 11 and Ubuntu 22.04. These workflows do not publish releases.
