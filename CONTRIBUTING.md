# 贡献指南

感谢你愿意改进 ExAstrisKit。提交 Issue 或 Pull Request 前请先阅读以下约定。

## 基本约定

- **不要上传游戏资源**：Issue、PR、测试样本和截图中不得包含游戏 APK、`Download` 数据、解包后的 `.ab`、模型、贴图、音频、字幕、语音文本或真实游戏截图。测试请使用合成样本或最小化的占位数据。
- **脱敏路径与日志**：粘贴日志前移除本机用户名、绝对路径、磁盘序列号、账号信息等。只保留复现所需的命令行和错误文本。
- **Issue 先描述环境**：版本（2.8-dev）、Windows 版本、Release ZIP 还是源码运行、完整命令、`doctor` 输出，以及期望/实际行为。功能请求请说明使用场景，而不是直接贴大段需求。
- **一个 PR 聚焦一件事**：避免混入无关格式化、重命名或依赖升级。行为变更请同时更新文档与测试。
- **不要提交构建产物**：`runtime/`、`tools/pylibs/`、`SHA256SUMS.txt`、`dist/`、`delivery/`、`work/` 与 `__pycache__/` 已被 `.gitignore` 忽略。发布包仅作为 GitHub Release 资产分发。

## 开发环境

需要 Windows x64 与 Python 3.11 x64（发布包使用 3.11.9 精简运行时）：

```powershell
py -3.11 -m pip install --no-deps -r requirements.txt
.\run_dev.cmd --self-test
```

不安装依赖时，也可以把已发布 ZIP 中的 `tools/pylibs/` 解出，并把该目录加入 `PYTHONPATH` 后运行：

```powershell
$env:PYTHONPATH = "tools\pylibs"
py -3.11 -B -X utf8 tools\game_catalog\launch.py --self-test
```

## 测试要求

- 提交前运行全部测试：`py -3.11 -B -X utf8 -m unittest discover -s tools\game_catalog -p "test_*.py" -v`（当前 54 个，应全部通过且无跳过）。
- 修复缺陷时请补回归测试；新增解析/导出逻辑请优先给出使用合成数据的单元测试，不依赖真实游戏文件。
- 涉及 `unpack` / `prepare` / 导出路径的改动，请额外验证：路径穿越拒绝、输出目录边界、失败不覆盖已有文件，以及 `--jobs 1` 路径。
- 涉及打包或入口脚本的改动，请用 `package_win.py` 构建一次 ZIP，并在干净目录解压运行 `Start.cmd --self-test`。

## 代码风格

- Python 遵循现有模块风格：标准库优先、显式导入、纯函数与小函数、错误信息具体可读；不引入未在 `requirements.txt` 与 `THIRD_PARTY_NOTICES.md` 中声明的运行时依赖。
- 注释与用户可见的错误信息以中文或简短英文为主；保持文档、`FORMAT.md` 和 `QUICK_START.txt` 与行为一致。
- C# 脚本保持与 Unity 6000.6.7f1 的兼容性；如改动 Unity 导入脚本，请说明实际验证的 Unity 版本与步骤。

## 许可

提交 PR 即表示你同意以 [MIT License](LICENSE) 授权你贡献的代码与文档，并确认你没有引入与 MIT 不兼容的第三方代码或游戏资源。新增第三方依赖需同时更新 `requirements.txt`、`THIRD_PARTY.txt`、`THIRD_PARTY_NOTICES.md` 与 `LICENSES/`。
