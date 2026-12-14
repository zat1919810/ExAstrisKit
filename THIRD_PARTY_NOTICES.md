# 第三方组件与许可说明

ExAstrisKit 自身的源代码、测试、文档与 Unity 编辑器脚本以 [MIT License](LICENSE) 发布。本文件汇总发布包中捆绑或可选使用的第三方组件、许可标识及许可文本位置。

> 本仓库与发布包**不包含**《来自星尘》游戏本体、APK、`Download` 数据、解包产物、音频、模型、贴图、字幕或语音文本。游戏数据及其相关权利归原权利人所有，不在本项目 MIT 许可范围内。

## 发布包构成

`ExAstrisKit-2.8-dev-win64.zip`（以及用 `tools/game_catalog/package_win.py` 重新构建的发布包）包含：

- **精简 CPython 3.11.9 x64 运行时**：位于 `runtime/`，包括 `python.exe`、`python311.dll`、`python311.zip`、`vcruntime140*.dll`、部分标准库扩展及以下本地库：
  - OpenSSL 3.0.13：`libcrypto-3.dll`、`libssl-3.dll`（Apache-2.0；`Copyright 1998-2024 The OpenSSL Authors`）。
  - libffi 8、SQLite 3、bzip2、XZ/lzma、zlib 等 CPython 自带或链接组件，声明见 `LICENSES/CPython-3.11.9.txt`。
- **Python 依赖**：位于 `tools/pylibs/`，与仓库根 [`requirements.txt`](requirements.txt) 中固定的 10 个发行包一致，版本与许可如下表。
- **可选外部组件**：vgmstream r2117（ISC）**不随包分发**；用户可自行从[官方发布页](https://github.com/vgmstream/vgmstream/releases/tag/r2117)下载，并解压到 `tools/vgmstream/dist/` 或通过 `--decoder` 指定。使用前请自行核对来源与哈希。

## 第三方 Python 组件

| 组件 | 版本 | 许可（SPDX） | 仓库内许可文本 | 备注 |
|---|---|---|---|---|
| [UnityPy](https://github.com/K0lb3/UnityPy) | 1.25.4 | MIT | [`MIT-UnityPy.txt`](LICENSES/MIT-UnityPy.txt) | 读取 Unity 序列化资产 |
| [astc-encoder-py](https://github.com/K0lb3/astc-encoder-py) | 0.1.12 | MIT（包装层）+ Apache-2.0（ARM astc-encoder） | [`MIT-astc-encoder-py.txt`](LICENSES/MIT-astc-encoder-py.txt)、[`Apache-2.0.txt`](LICENSES/Apache-2.0.txt) | `_encoder_*.pyd` 静态包含 ARM astc-encoder；`Copyright (c) ARM Limited` |
| [texture2ddecoder](https://github.com/K0lb3/texture2ddecoder) | 1.0.6 | MIT | [`MIT-texture2ddecoder.txt`](LICENSES/MIT-texture2ddecoder.txt) | 纹理解码 |
| [lz4](https://github.com/python-lz4/python-lz4) | 4.4.5 | BSD-3-Clause（绑定）+ BSD-2-Clause（liblz4） | [`BSD-3-Clause-python-lz4.txt`](LICENSES/BSD-3-Clause-python-lz4.txt)、[`BSD-2-Clause-liblz4.txt`](LICENSES/BSD-2-Clause-liblz4.txt) | `_version`、block/frame 扩展包含 liblz4 |
| [Pillow](https://python-pillow.org/) | 13.0.0 | MIT-CMU | [`MIT-CMU-pillow.txt`](LICENSES/MIT-CMU-pillow.txt) | PNG 读写与解码辅助 |
| [attrs](https://www.attrs.org/) | 26.1.0 | MIT | [`MIT-attrs.txt`](LICENSES/MIT-attrs.txt) | UnityPy 依赖 |
| [Brotli](https://github.com/google/brotli) | 1.2.1 | MIT | [`MIT-brotli.txt`](LICENSES/MIT-brotli.txt) | UnityPy 依赖 |
| [fsspec](https://github.com/fsspec/filesystem_spec) | 2026.9.0 | BSD-3-Clause | [`BSD-3-Clause-fsspec.txt`](LICENSES/BSD-3-Clause-fsspec.txt) | UnityPy 依赖 |
| [archspec](https://github.com/archspec/archspec) | 0.2.6 | Apache-2.0 OR MIT | [`Apache-2.0.txt`](LICENSES/Apache-2.0.txt)、[`MIT-archspec.txt`](LICENSES/MIT-archspec.txt)、[`NOTICE-archspec.txt`](LICENSES/NOTICE-archspec.txt) | 依赖 |
| [tpk_ar](https://pypi.org/project/tpk-ar/) | 0.2.4 | MIT | [`MIT-tpk_ar.txt`](LICENSES/MIT-tpk_ar.txt) | UnityPy 的 TPK 支持 |

原始发布包的 `tools/pylibs/*.dist-info/` 中亦保留了各 wheel 自带的许可文件；`THIRD_PARTY.txt` 为 `package_win.py` 自动生成的包名清单。

## 关于 2.8 原始 ZIP 的许可补充

交付目录中的原始 `ExAstrisKit-2.8-dev-win64.zip` 生成于本仓库整理之前，未包含仓库根新增的 `LICENSE`、`LICENSES/` 和本说明，存在以下需要留意的许可打包缺口：

1. `runtime/LICENSE.txt` 未单独列出 OpenSSL 3.0.13 的版权声明。OpenSSL 采用 Apache-2.0；本仓库已在 `LICENSES/Apache-2.0.txt` 与上表中补充归属。工具可完全离线运行，后续版本可评估移除未使用的 `_ssl.pyd`、`_hashlib.pyd` 与 OpenSSL DLL，或继续随包附带本说明与许可文本。
2. `astc_encoder_py` 的 `LICENSE` 只覆盖 MIT 包装层；`_encoder_*.pyd` 内静态链接的 ARM astc-encoder 为 Apache-2.0。已在本仓库与重新构建的发布包中补充 Apache-2.0 文本与归属。
3. `lz4` 的 `dist-info` 许可文件只覆盖 python-lz4（BSD-3-Clause）；liblz4 上游 BSD-2-Clause 文本已在 `LICENSES/BSD-2-Clause-liblz4.txt` 中补充。
4. `THIRD_PARTY.txt` 仅列出包名，未包含 SPDX 标识。本仓库通过 `LICENSE`、`LICENSES/`、`THIRD_PARTY_NOTICES.md` 提供完整信息。

用仓库中的 `package_win.py` 重新构建发布包时，会自动把 `LICENSE`、`LICENSES/`、`THIRD_PARTY_NOTICES.md` 打入 ZIP，并在 `THIRD_PARTY.txt` 中指向这些文件。**建议**：优先发布重新构建的版本；若直接分发原始 2.8 ZIP，请同时附带本文件与 `LICENSES/`（例如作为 Release 附加资产）。
