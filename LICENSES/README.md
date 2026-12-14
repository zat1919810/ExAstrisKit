# 许可文本索引

本目录汇总 ExAstrisKit 及发布包内第三方组件的许可文本，便于在仓库和 Release 中一并分发。

| 文件 | 适用组件 | 说明 |
|---|---|---|
| [`CPython-3.11.9.txt`](CPython-3.11.9.txt) | CPython 3.11.9（精简运行时） | 包含 PSF、BeOpen、CNRI、CWI、zlib、bzip2、libffi、Microsoft Distributable Code 等声明；发布包内为 `runtime/LICENSE.txt` |
| [`Apache-2.0.txt`](Apache-2.0.txt) | archspec；OpenSSL 3；ARM astc-encoder | 三处均使用 Apache License 2.0；归属信息见 [`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md) |
| [`MIT-archspec.txt`](MIT-archspec.txt)、[`NOTICE-archspec.txt`](NOTICE-archspec.txt) | archspec 0.2.6 | 双许可 Apache-2.0 OR MIT |
| [`MIT-astc-encoder-py.txt`](MIT-astc-encoder-py.txt) | astc-encoder-py 0.1.12 | 仅覆盖 Python 包装层；ARM astc-encoder 本体为 Apache-2.0 |
| [`MIT-attrs.txt`](MIT-attrs.txt) | attrs 26.1.0 | |
| [`MIT-brotli.txt`](MIT-brotli.txt) | Brotli 1.2.1 | |
| [`BSD-3-Clause-fsspec.txt`](BSD-3-Clause-fsspec.txt) | fsspec 2026.9.0 | |
| [`BSD-3-Clause-python-lz4.txt`](BSD-3-Clause-python-lz4.txt) | python-lz4 4.4.5 | 仅覆盖 Python 绑定；liblz4 本体为 BSD-2-Clause |
| [`BSD-2-Clause-liblz4.txt`](BSD-2-Clause-liblz4.txt) | liblz4（随 lz4 4.4.5 捆绑） | 上游文本：<https://github.com/lz4/lz4/blob/dev/lib/LICENSE> |
| [`MIT-CMU-pillow.txt`](MIT-CMU-pillow.txt) | Pillow 13.0.0 | MIT-CMU |
| [`MIT-texture2ddecoder.txt`](MIT-texture2ddecoder.txt) | texture2ddecoder 1.0.6 | |
| [`MIT-tpk_ar.txt`](MIT-tpk_ar.txt) | tpk_ar 0.2.4 | |
| [`MIT-UnityPy.txt`](MIT-UnityPy.txt) | UnityPy 1.25.4 | |

发布包中的 `tools/pylibs/*.dist-info/` 也保留了各 wheel 自带的许可文件。可选的 **vgmstream r2117** 不随本仓库或发布包分发，用户需自行从[官方发布页](https://github.com/vgmstream/vgmstream/releases/tag/r2117)获取并遵守其 ISC 许可。

若你重新分发发布包，请将本目录、[`LICENSE`](../LICENSE) 与 [`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md) 一并保留。
