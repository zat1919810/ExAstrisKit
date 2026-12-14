# 更新日志

## 2.8-dev — 2026-12-14

首个公开整理版本，对应 `ExAstrisKit-2.8-dev-win64.zip`。主要能力：

- 从本地 Android `20241223213635oDdvGf` 数据读取清单并建立 SQLite 索引；支持按演出或资源计算依赖、断点续解与 SHA-256 回执校验，以及全量解包/扫描/报表流程。
- 导出标准 UnityFS、纹理 PNG/原始数据、OBJ/FBX/GLB/glTF 网格、骨架与蒙皮、原生 BlendShape、动画曲线、材质、Prefab/组件、地图分块、Animator、Shader/Vulkan SPIR-V 与 NodeCanvas 行为树。
- 将角色预制体组装为可导入 Blender 的 GLB/glTF（网格、骨架、蒙皮、可用形态键、基础色贴图与可选动画），并提供 Unity Editor 脚本生成 AnimatorController 与 Timeline 预览。
- 索引 Wwise BNK/WEM 音频，配合用户自行提供的 vgmstream r2117 导出 PCM WAV；保留中日语音关联。
- 提供 54 个基于合成样本的离线单元测试，以及 `--self-test` 程序包文件校验。
- 提供独立的中文使用指南与项目介绍 [`GUIDE.md`](GUIDE.md)，覆盖安装、菜单速查、常见任务、输出说明、Blender/Unity 导入与排错。
- 新增 GitHub 仓库配套：MIT 许可、第三方许可清单与文本、贡献/安全指南、Issue/PR 模板、Windows CI 与发布包构建脚本。

已知限制与后续计划：

- 游戏 Shader、多 Pass 材质、完整场景组装与演出播放仍需下游处理；未识别的组件布局保留原始字节，未解析的绑定/引用在清单中标记。
- 2.8 原始 ZIP 的第三方许可打包缺口与补全方式见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)；后续版本将把 `LICENSE`、`LICENSES/` 与声明文件直接打入发布包，并评估移除离线运行不需要的 OpenSSL 组件。
