## 变更摘要

<!-- 这个 PR 解决了什么问题？改动范围是什么？关联 Issue：Fixes #... -->

## 变更类型

- [ ] 缺陷修复
- [ ] 新功能 / 导出能力
- [ ] 文档或打包改进
- [ ] 重构或测试补充（行为不变）

## 测试

- [ ] `py -3.11 -B -X utf8 tools\game_catalog\launch.py --self-test`（54 个测试全部通过）
- [ ] 新增/修改的逻辑已补充合成样本测试
- [ ] 若涉及入口脚本或打包：已构建 ZIP 并在干净目录解压运行 `Start.cmd --self-test`
- [ ] 若涉及真实游戏数据冒烟测试：已记录版本与命令，且**未**提交任何游戏数据或产物

## 合规检查

- [ ] 未包含游戏 APK、`Download`、解包 `.ab`、模型、贴图、音频、字幕、语音文本、真实截图或未脱敏日志
- [ ] 未提交 `runtime/`、`tools/pylibs/`、`SHA256SUMS.txt`、`dist/` 等构建产物
- [ ] 如新增第三方依赖：已更新 `requirements.txt`、`THIRD_PARTY.txt`、`THIRD_PARTY_NOTICES.md` 与 `LICENSES/`
- [ ] 如改动行为：已同步更新 `README.md` / `README_EN.md` / `FORMAT.md` / `QUICK_START.txt` 中受影响的部分
- [ ] 我同意以 [MIT License](../LICENSE) 授权本次贡献，并确认未引入与 MIT 不兼容的代码或资源
