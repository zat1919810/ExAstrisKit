# ExAstrisKit

**Local unpacking and export toolkit for *Ex Astris* (`来自星尘`) — Windows x64, 2.8 dev**

![Platform](https://img.shields.io/badge/platform-Windows%20x64-0078D4)
![Runtime](https://img.shields.io/badge/runtime-Python%203.11.9-3776AB)
![License](https://img.shields.io/badge/license-MIT-green)

> **Legal / compliance notice**: This repository and its release archives contain **only the toolkit, source code, tests and documentation**. They do **not** include the game, APK, `Download` data, extracted UnityFS bundles, models, textures, audio, subtitles, voice text or screenshots. Use ExAstrisKit only with game data you legally own and are allowed to process. This is an independent project and is not affiliated with, sponsored by, or endorsed by Hypergryph or the *Ex Astris* rights holders. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and [LICENSE](LICENSE).

The primary documentation is in Chinese: **[README.md](README.md)**. For a step-by-step Chinese user guide and project introduction, read **[GUIDE.md](GUIDE.md)**. Format conventions are documented in [FORMAT.md](FORMAT.md), and a forwardable quick-start sheet is in [QUICK_START.txt](QUICK_START.txt).

## Download and run

1. Download `ExAstrisKit-2.8-dev-win64.zip` and its `.sha256` file from [Releases](../../releases). The ZIP is about 12.7 MB and bundles a reduced CPython 3.11.9 runtime.
2. Extract the whole archive to a short writable path such as `D:\EA`. Do not run it from inside the archive.
3. Double-click **Start.cmd**. No administrator rights and no separate Python installation are required.
4. Provide a source directory containing `apk\base.apk` and the complete `data\files\Download\` tree, plus a separate output directory (`--work`).
5. Pick option **1** to check the environment, or **3** to unpack the sample cutscene `C01/CS_C01_RS_08_DlgMeetMaster`. Option **9** (or `Start.cmd --self-test`) runs the offline self-test using synthetic fixtures only; no game files are needed.

The 2.8 release has been tested against Android build `20241223213635oDdvGf`. WAV export additionally requires the official **vgmstream r2117 Windows x64** build; it is not bundled. See [README.md](README.md#wwise-音频) for placement and `--decoder` usage.

## What it does

- Builds a SQLite catalog from local game manifests and searches assets, bundles, objects, components and cutscenes.
- Reconstructs standard UnityFS bundles from the local Android archive and supports resumable, receipt-verified partial or full extraction.
- Exports cutscene timelines, tracks, clips, camera/character bindings, faces, eye/lip curves, audio links and story reports.
- Exports textures (PNG/raw), individual meshes (OBJ/FBX/GLB/glTF), skeletons, skin weights and BindPose, native BlendShapes, materials and animation curves.
- Assembles character prefabs into GLB/glTF with meshes, skinning, supported morphs, embedded base-color textures and optional matching animations.
- Exports prefab hierarchies and component fields, map chunks, Animator controllers, Shaders/Vulkan SPIR-V and NodeCanvas behaviour trees.
- Indexes Wwise BNK/WEM audio and, with a user-provided vgmstream decoder, exports PCM WAV.
- Ships Unity Editor scripts to rebuild editable AnimatorController and Timeline previews from exported JSON.
- Runs entirely offline and includes 54 synthetic unit tests (`--self-test`). Not every reverse-engineered feature is covered; see the Chinese README for verified scope and limitations.

## From source

Requires Windows x64 and **Python 3.11 x64**. The repository intentionally does not commit `runtime/`, `tools/pylibs/` or `SHA256SUMS.txt`; those are release-build artifacts.

```powershell
py -3.11 -m pip install --no-deps -r requirements.txt
.\run_dev.cmd --self-test
.\run_dev.cmd --root D:\EA_source --work D:\EA_work doctor
```

`run_dev.cmd` prefers `py -3.11` and falls back to `python` on `PATH`. `Start.cmd` is the entry point for release archives that contain `runtime/`. `requirements.txt` pins the 10 distributions bundled in `tools/pylibs/`; `--no-deps` avoids pulling optional packages that are not part of the release.

Run tests directly:

```powershell
py -3.11 -B -X utf8 tools\game_catalog\launch.py --self-test
```

In a source checkout there is no `SHA256SUMS.txt`, so the self-test runs the 54 unit tests only; in a release ZIP it also verifies every file listed in `SHA256SUMS.txt` (404 files in the initial 2.8 archive).

Build a release ZIP with a full CPython 3.11 x64 installation and a populated `tools/pylibs/` directory:

```powershell
py -3.11 tools\game_catalog\package_win.py --name ExAstrisKit-2.8-dev-win64
# dist\ExAstrisKit-2.8-dev-win64.zip and .sha256
```

## License and third-party components

Original ExAstrisKit code and documentation are released under the [MIT License](LICENSE). The bundled CPython runtime and third-party Python packages remain under their own licenses; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and [LICENSES/](LICENSES/). Game content is not covered by this project's license and is not distributed here.
