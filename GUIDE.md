# ExAstrisKit 中文使用指南与项目介绍

> 适用版本：**ExAstrisKit 2.8 开发版**（Windows x64）  
> 已验证游戏数据版本：Android `20241223213635oDdvGf`  
> 仅用于处理你自行合法持有的本地游戏数据。本项目与鹰角网络（Hypergryph）及《来自星尘》官方无关，仓库与发布包不包含游戏本体或任何游戏资源。

本文面向第一次接触 ExAstrisKit 的使用者：前半部分介绍它是什么、能做什么，后半部分给出从解压到导出模型、贴图、演出数据和导入 Unity 的完整操作步骤。更深入的格式约定见 [FORMAT.md](FORMAT.md)，完整命令参考见 [README.md](README.md)，一页纸速查见 [QUICK_START.txt](QUICK_START.txt)。

---

## 一、项目介绍

### 1.1 它是什么

**ExAstrisKit** 是一套面向《来自星尘》（Ex Astris）Android 版本地数据的离线解包与导出工具。它把游戏包内的归档、清单、预制体、动画、贴图、音频等资源转换成通用格式（UnityFS、PNG、GLB/glTF、FBX、OBJ、WAV、SPIR-V、JSON、CSV 等），供模型查看、二次创作、技术研究、渲染还原和下游工具链使用。

它和“一键解压出全部文件”的通用解包器不同：ExAstrisKit 围绕**演出与角色资产**组织了索引、依赖分析、可复现导出和 Unity 导入流程，尽量在导出结果里保留来源、引用关系和未解析部分，而不是静默丢弃。

### 1.2 它能做什么

| 方向 | 能力 |
|---|---|
| 索引与检索 | 读取本地清单建立 SQLite 索引；按关键词搜索资源路径、包名、对象、组件与演出；列出依赖与体积；支持按需解包与全量解包 |
| 归档还原 | 将本地 Android 归档还原为标准 UnityFS；写回执、SHA-256 校验、断点续跑、损坏修复与只读核验 |
| 演出数据 | 导出时间轴、轨道、关键帧、相机/角色引用、对白字幕键、音频事件、表情、眨眼、眼动、注视和口型曲线；可单独导出薇的口型映射 |
| 贴图 | 导出 PNG 或带格式、尺寸、mip 信息的原始数据；清单记录包名、原名、色彩空间原值、采样设置与 SHA-256 |
| 网格与骨架 | 导出 OBJ / FBX / GLB / glTF 几何；独立骨架层级、局部/世界变换、蒙皮权重、骨骼槽与 BindPose JSON；原生 BlendShape JSON |
| 角色组装 | 按预制体组装可导入 Blender 的角色 GLB/glTF，包含启用的网格、骨架、蒙皮、可用形态键、基础色贴图和可选骨骼动画 |
| 动画与材质 | 解码 ACL 压缩动画并导出曲线、事件、绑定；导出材质参数、贴图与 Shader 引用；按画质/TAAU 档位提取原 Shader 与 Vulkan SPIR-V |
| 场景与逻辑 | 导出 Prefab 对象树、组件字段与引用；地图分块与关联子关卡；Animator 状态机/混合树；NodeCanvas 行为树与黑板 |
| 音频 | 索引 Wwise BNK/WEM、事件、媒体与中日语音关联；配合用户自行准备的 vgmstream r2117 导出 PCM WAV |
| Unity 集成 | 用包内 Editor 脚本把导出的控制器/演出 JSON 还原为可编辑的 `.controller`、`.anim`、`.playable` 和预览预制体 |

### 1.3 它不做什么

- **不提供游戏下载**：不包含游戏本体、APK、`Download` 数据、账号、登录或在线服务，也不绕过付费/在线限制。
- **不是完整游戏还原器**：游戏 Shader、多 Pass 材质、完整场景组装、Timeline 运行时行为、Wwise 音频混合与演出播放仍需下游处理；未识别的组件布局保留原始字节，未解析的引用会在清单中标记。
- **不是通用 Unity 解包器**：只实现了已声明版本的归档布局；遇到其他格式会明确失败，不猜测覆盖。
- **不保证“开箱即渲染”**：导出的 GLB 是基础色预览与可用骨骼动画；完整角色渲染（Toon/皮肤/眼睛/布料等）仍需在 Blender/Unity/引擎中重建。

### 1.4 设计特点

- **离线运行**：发布 ZIP 内置精简 Python 3.11.9 运行时与依赖，不需要联网或另装 Python。
- **可复现、可验证**：发布包带 `SHA256SUMS.txt`；解包输出按包记录回执，可随时 `--check`/`--verify`；归档先写临时文件再发布，失败不覆盖已有文件。
- **按需而非全量**：试解一段演出只解它依赖的包（示例场景为 155 个），无需先解全游戏（约 19,500 个包）。
- **诚实标注未知**：组件按 `decoded` / `partial` / `raw` / `unavailable` 标注读取状态；角色绑定冲突写入 `review.csv`，不会自动乱配。
- **自带离线测试**：54 个基于合成样本的单元测试，`--self-test` 不读取任何游戏文件。

---

## 二、准备与安装

### 2.1 系统要求

- Windows 10/11 x64（无需管理员权限）。
- 发布 ZIP 约 12.7 MB；解压后约 27 MiB。
- 推荐至少 5 GiB 可用空间用于单场景试解与导出；**全量解包**建议预留 **10 GiB 以上**（UnityFS 输出约 7.48 GiB，另有索引、PNG、WAV 等）。
- 可选：官方 **vgmstream r2117 Windows x64**，仅在需要导出 WAV 时使用。

### 2.2 下载与校验

1. 从 GitHub 仓库的 **Releases** 下载 `ExAstrisKit-2.8-dev-win64.zip` 与同名 `.sha256` 文件。
2. 校验 SHA-256（PowerShell）：

   ```powershell
   Get-FileHash .\ExAstrisKit-2.8-dev-win64.zip -Algorithm SHA256
   Get-Content .\ExAstrisKit-2.8-dev-win64.zip.sha256
   ```

  两处哈希应一致；Release 页面的 `.sha256` 附件记录了对应版本哈希。

3. **完整解压**到可写短路径，例如 `D:\EA`。不要在压缩软件里直接双击运行。
4. 双击 `Start.cmd`。无需管理员权限，也无需安装 Python。

### 2.3 准备原始数据目录

工具处理的是**本地 Android 游戏数据**，不是单个 APK，也不是模拟器虚拟磁盘或 Unity 工程。请准备如下目录结构：

```text
D:\EA_source\
  apk\
    base.apk
  data\
    files\
      Download\
        files_list.json
        ab\
          ...
        ...其他清单文件...
```

- `data\files\Download` 必须完整保留（**不只是 `ab` 目录**）；`apk\base.apk` 与 `Download` 的版本必须一致。
- 原始目录保持只读即可，工具不会修改 APK 与 Download。
- 输出目录（`--work`）必须是**独立、可写、短路径**（例如 `D:\EA_work`）；不要指向原始目录、`apk`、`Download` 或其他版本已使用的输出目录。
- 建议路径尽量短，避免接近 Windows 路径长度上限。

### 2.4 首次自检

还没有准备游戏数据时，也可以先验证工具是否完整：

```powershell
.\Start.cmd --self-test
```

预期输出类似：

```text
程序包校验通过：423 个文件。      # 数量取决于发布包构建；原始 2.8 ZIP 为 404
...................................
Ran 54 tests in 0.09s
OK
```

自检只使用合成样本，不读取游戏文件。也可以双击 `Start.cmd` 后在菜单中选择 **9**。

---

## 三、快速上手：10 分钟试解一段演出

下面以示例演出 `C01/CS_C01_RS_08_DlgMeetMaster` 为例，完整走一遍流程。

### 3.1 启动与检查环境

1. 双击 `Start.cmd`。
2. 按提示输入或拖入原始目录（例如 `D:\EA_source`），回车。
3. 输入独立输出目录（例如 `D:\EA_work`），回车。
4. 选择 **1**（检查环境和目录）。看到 `Game version: 20241223213635oDdvGf`、各依赖 `OK`、`Ready.` 即表示环境正常。

### 3.2 解一段演出

1. 在主菜单选择 **3**（解一段演出）。
2. 提示演出名称时直接回车，使用默认示例；或输入你在菜单 **2** 中查到的演出键。
3. 询问“同时导出 PNG？”时可选 `y`（导出演出依赖的贴图）或直接回车跳过。
4. 首次会自动建立索引并只解依赖包；示例数据下会选中约 155 个 bundle、写出约 123 MB，通常十余秒完成。

完成后，在输出目录中查看：

```text
D:\EA_work\
  decrypted\                  # 来自 data/files/Download 的标准 UnityFS 副本
  decrypted_apk\assets\ab\    # 来自 APK 的标准 UnityFS 副本
  game_catalog\
    catalog.sqlite            # 清单/资源/依赖索引
    objects.sqlite            # 已解包对象索引
    receipts.sqlite           # 输出回执
    story\single\C01\CS_C01_RS_08_DlgMeetMaster\
      scene.json              # 时间轴、轨道、clips、绑定、曲线、事件等
      clips.csv / markers.csv / bindings.csv / review.csv / audio_links.csv / plan.csv
    textures\                 # 导出的 PNG 与 png_*.csv 清单
```

### 3.3 检查结果

- `scene.json` 中确认 `tracks`、`clips`、`markers` 等字段；示例测试数据得到 58 条轨道、331 个 clip、35 个 marker（不同版本数据会有差异）。
- 打开 `game_catalog\textures\*.csv` 查看每张贴图的来源包、PathID、原名、宽高、格式与色彩空间。
- 想看角色 GLB：菜单 **23**，按提示输入完整角色预制体路径（或直接回车试默认示例），详见 [第六节](#六输出文件与导入)。

> 更详细的命令行写法见下一节；菜单与命令行等价，只是把参数逐个问出来。

---

## 四、菜单功能速查

| 菜单 | 功能 | 说明 |
|---:|---|---|
| 1 | 检查环境和目录 | 等价于 `doctor`：运行时、依赖、源目录、游戏版本、已建索引与磁盘空间 |
| 2 | 按关键词查演出 | 在 `scenes` 中搜索演出键；回车列出全部 |
| 3 | 解一段演出（含时间轴） | 等价于 `prepare --scene <键>`；首次自动建索引，可同时导出 PNG |
| 4 | 解薇的场景预制体和 PNG | 试解默认角色场景预制体及其依赖、贴图 |
| 5 | 薇的口型映射 | 等价于 `lips --name Hime`，导出 `lip_map_Hime.json` |
| 6 | 自选资源路径和依赖 | 先搜资源，再输入完整路径或包名执行 `prepare` |
| 7 | 全量解包、索引和剧情分析 | 耗时/占空间；会更新工具索引与报表，不改原包；需输入 `YES` 确认 |
| 8 | 核验已登记的全部解包结果 | `unpack --cached --check`，只核验、不写文件 |
| 9 | 离线自测 | 校验程序包并运行 54 个合成样本测试 |
| 10 | 导出网格（GLB / OBJ / FBX / glTF） | 独立几何；支持按网格名筛选、指定格式 |
| 11 | 导出骨架和层级 JSON | 预制体 Transform 树或 Avatar 骨架 |
| 12 | 导出蒙皮权重及 BindPose JSON | 顶点权重、骨骼槽、逆绑定矩阵 |
| 13 | 按关键词查资源路径 | 在 `assets` 中搜索完整资源路径与对应包名 |
| 14 | 导出动画曲线 JSON | 可指定骨架资源解析绑定路径哈希 |
| 15 | 导出材质参数 JSON | 可同时按画质/TAAU 档位提取原 Shader 与 SPIR-V |
| 16 | 导出原生 BlendShape JSON | 通道、帧权重、源顶点索引与位置/法线/切线增量 |
| 17 | 导出预制体与组件 JSON | 对象树、变换、组件槽与已解码字段；未解码部分保留原始字节 |
| 18 | 导出地图分块与关联资源 | 分块对象树、玩法配置、灯光、探针、烘焙贴图、后处理与 NavMesh 关联 |
| 19 | 导出 Animator 控制器数据 | 状态机、过渡、混合树、AvatarMask、OverrideController |
| 20 | 导出 Shader 与 Vulkan 程序 | Pass、关键字、变体、ComputeShader 内核、SPIR-V；`--builtin` 读取 APK 内置 Shader |
| 21 | 导出 NodeCanvas 行为数据 | 行为树、节点连线、任务序列化参数、Owner 与 Blackboard |
| 22 | 索引 Wwise 音频或导出 WAV | 可按库/事件/媒体/全量索引；WAV 需 vgmstream |
| 23 | 组装角色 GLB（可附动画） | 按完整预制体路径组装模型，可附加动画资源 |
| 24 | 准备 Unity 控制器或时间轴 | 生成 `unity_*.json`，配合包内 Editor 脚本导入 Unity |
| 0 | 退出 | |

---

## 五、常见任务与 CLI 示例

在解压目录中打开 PowerShell。全局参数 `--root`、`--work` 放在子命令**前面**；`Start.cmd` 未指定 `--work` 时默认写到程序旁的 `work`。

```powershell
$s = 'D:\EA_source'          # 原始数据目录
$w = 'D:\EA_work'            # 独立输出目录
$scene = 'C01/CS_C01_RS_08_DlgMeetMaster'
$p = 'Assets/Res/Prefabs/Characters/Hime/P_MS_Tpose_hero_01_scene.prefab'
```

### 5.1 环境检查、索引与搜索

```powershell
.\Start.cmd --self-test
.\Start.cmd --root $s --work $w doctor
.\Start.cmd --work $w find 'hero_01' --in assets --limit 30
.\Start.cmd --work $w find 'hero_01' --in objects --limit 10
.\Start.cmd --work $w find 'FaceTrack' --in components --limit 3   # 需要先 components
```

- `--in` 可选：`assets` / `bundles` / `files` / `scenes` / `objects` / `components`。
- `find` 为字面子串、大小写不敏感。

### 5.2 按需解包与演出数据

```powershell
# 试解一段演出并导出 PNG
.\Start.cmd --root $s --work $w prepare --scene $scene --verify --png

# 只查某段演出的依赖与源大小
.\Start.cmd --work $w plan --scene $scene

# 导出/重导某段演出的时间轴与报表
.\Start.cmd --work $w story --scene $scene

# 已解包后核验输出
.\Start.cmd --root $s --work $w unpack --scene $scene --check
```

### 5.3 贴图、网格、骨架、蒙皮与形态键

```powershell
# 按资源名筛选贴图；默认 PNG，--raw 导出原始数据+mip
.\Start.cmd --work $w textures --name 'hero_01' --raw

# 导出独立网格（GLB / OBJ / FBX / glTF / all）
.\Start.cmd --root $s --work $w mesh $p --prepare --format all

# 只按包内实际 Mesh 名导出（首次需 --prepare 或已有缓存）
.\Start.cmd --work $w mesh --name 'Mod_hero_01_scene_body_LOD1' --format glb

# 骨架、蒙皮与 BindPose
.\Start.cmd --work $w skeleton $p
.\Start.cmd --work $w skin $p

# 原生 BlendShape（支持确切包名 + PathID 精确定位）
$b = 'assets/res/prefabs/effect/scene/cutsceneeffect/c03_effect/cs_c03_tw_01_sungoesout/p_scene_sungoesout03.prefab.ab'
.\Start.cmd --root $s --work $w blendshape $b --prepare --id '-5643396952189443245'
```

说明：`mesh` 默认写 GLB；`--format all` 同时写四种格式。GLB/glTF 中的 `_UNITY_VERTEX_ID` 用于把导入顶点映射回源网格行号，配合 `skin` 清单查权重。

### 5.4 组装角色 GLB 与附加动画

```powershell
# 组装角色（贴图随 GLB 内嵌）
$actor = 'Assets/Res/Prefabs/NPCs/C01/Skin_NPC_O2.prefab'
.\Start.cmd --root $s --work $w model $actor --prepare

# 另存为 glTF，或不嵌入贴图
.\Start.cmd --work $w model $actor --format gltf
.\Start.cmd --work $w model $actor --no-textures

# 附加动画：可重复 --animation；用 #PathID 指定单个片段
$walk = 'Assets/ArtRes/Characters/hero_04/Animation/scene/Ani_hero_04_walk.fbx'
$idle = 'Assets/ArtRes/Characters/hero_04/Animation/scene/Ani_hero_04_idle.fbx'
.\Start.cmd --root $s --work $w model $actor --animation $walk --animation $idle --prepare

$smile = 'Assets/ArtRes/Characters/hero_01/Animation/face/Ani_hero_01_Scene_AssistMouth.fbx'
.\Start.cmd --root $s --work $w model $p --animation "${smile}#-4402618440294836172" --prepare
```

- 组装结果按预制体写 GLB，位于 `game_catalog\model\`。
- 工具会跳过已识别的投影、水面交互与遮挡辅助材质；基础色预览沿材质槽查贴图，支持 UV 缩放偏移。
- 若指定的预制体没有直接网格，工具会在已识别组件里查找模型路径，并把多套明确引用的模型分别列入清单（例如 `Skin_NPC_O2.prefab` 会追到 `P_MS_Tpose_hero_04.prefab`；Owl 的场景模型为 `Assets/Res/Prefabs/Characters/Owl/P_MS_Tpose_hero_03_scene.prefab`）。
- 动画只匹配模型预制体层级中的完整绑定路径；`animation_attempts` 会记录每个模型的绑定结果与未解析路径。根运动、事件、材质/形态权重曲线、Animator 分层混合仍需下游处理。

### 5.5 动画、材质与 Shader

```powershell
$a = 'Assets/ArtRes/Characters/hero_01/Animation/scene/Ani_hero_01_walk.fbx'
$m = 'Assets/ArtRes/Characters/hero_01/Materials/M_hero_01_1_Ribbon.mat'

.\Start.cmd --root $s --work $w animation $a --rig $p --prepare
.\Start.cmd --root $s --work $w material $m --prepare

# 从材质指针定位原 Shader：full / hq-taau-on / hq-taau-off / mq... / lq...
.\Start.cmd --root $s --work $w material $m --shader-profile hq-taau-on --prepare
```

动画 JSON 保留 Unity 坐标与原始曲线时间结构；材质 JSON 保留序列化参数、Texture 缩放偏移、关键字与渲染设置。Shader 导出包含 Pass、关键字、变体、压缩/解压段与 Vulkan SPIR-V；`.spv` 是编译产物，不是可直接跨引擎运行的 Shader 源码。

### 5.6 Prefab、地图、Animator、Shader 与行为树

```powershell
$chunk = 'Assets/Res/Maps/C01/Chunks/C01_CentralMine_Plaza.prefab'
$controller = 'Assets/ArtRes/Characters/hero_01/AC_Hero_01_Scene.controller'

.\Start.cmd --root $s --work $w prefab $p --prepare
.\Start.cmd --root $s --work $w scene $chunk --prepare
.\Start.cmd --root $s --work $w animator $controller --prepare
.\Start.cmd --root $s --work $w shader --builtin
.\Start.cmd --root $s --work $w behaviour assets/res/scriptableobjects/ai.ab --prepare
```

已有全量对象索引时，`animator --all`、`shader --all` 可批量导出。地图与部分组件（探针、特殊后处理等）可能保留原始字段或字节；NodeCanvas 与 Animator 保存静态序列化数据，实际执行还需原运行环境核对。

### 5.7 Wwise 音频索引与 WAV 导出

```powershell
# 仅索引（不需要解码器）
.\Start.cmd --root $s --work $w audio --all --index-only
.\Start.cmd --root $s --work $w audio --event 'Play_Roy_Ext' --language Chinese --index-only

# 导出 WAV：先把官方 vgmstream r2117 解压到 tools\vgmstream\dist\
.\Start.cmd --root $s --work $w audio --media 'CG_C00_TA_Main_EntertheGame_008' --language Chinese

# 或显式指定解码器 EXE
.\Start.cmd --root $s --work $w audio --media '...' --language Japanese --decoder 'D:\tools\vgmstream\vgmstream-cli.exe'
```

vgmstream 官方发布页：<https://github.com/vgmstream/vgmstream/releases/tag/r2117>。请从官方渠道下载并自行核对来源；工具不随包分发 vgmstream。`--language` 可选 `Chinese` / `Japanese` / `SFX`；直接输出为 PCM WAV。

### 5.8 Unity Animator 与 Timeline 导入

```powershell
$owl = 'Assets/Res/Prefabs/Characters/Owl/P_MS_Tpose_hero_03_scene.prefab'
$ac = 'Assets/ArtRes/Characters/hero_03/AC_Hero_03_Scene.controller'

.\Start.cmd --root $s --work $w unity --controller $ac --rig $owl --prepare
.\Start.cmd --root $s --work $w unity --scene 'C03/CS_C03_TW_01_SunGoesOut' --prepare
```

在 Unity 工程安装 `com.unity.timeline` 与 `com.unity.nuget.newtonsoft-json`，把包内 `tools\game_catalog\unity` 整个复制到工程的 `Assets\ExAstrisKit`。打开 **Tools → ExAstris Kit → Import Animator or Timeline**，选择命令输出的 `unity_*.json`（同目录需有 `clip_*.json`）。导入器会在 `Assets/ExAstrisImported` 创建资源、`Source.json` 与 `ImportReport.json`。已在 Unity 编辑器 `6000.6.7f1` 实测。

### 5.9 全量模式

全量模式耗时且占空间，通常只在需要全局搜索、全量报表或批量导出时使用：

```powershell
.\Start.cmd --root $s --work $w build
.\Start.cmd --root $s --work $w unpack --all --jobs 4 --verify
.\Start.cmd --work $w scan --all
.\Start.cmd --root $s --work $w build --skills --verify
.\Start.cmd --work $w report
.\Start.cmd --work $w timelines
.\Start.cmd --work $w components
.\Start.cmd --work $w story --all
.\Start.cmd --root $s --work $w lips
```

- `--jobs` 默认 2、范围 1–8；内存不足用 1。全量输出约 7.48 GiB，连同索引至少预留 10 GiB（不含输入和额外 PNG）。
- `--skills` 需要先解出 `assets/data/skill.ab`。
- 批处理/受限环境若遇到 `WinError 5`（命名管道被禁用），给 `prepare` / `unpack` 加 `--jobs 1`；普通 Windows 桌面不受影响。

---

## 六、输出文件与导入

### 6.1 输出目录速查

以下路径均相对 `--work` 输出目录：

| 路径 | 内容 |
|---|---|
| `decrypted\`、`decrypted_apk\assets\ab\` | 分开保存两个来源的标准 UnityFS 副本，保留 `.ab` 路径；不要打平、合并同名文件或当作 Unity 工程直接打开 |
| `game_catalog\catalog.sqlite` | 清单、资源路径、依赖、演出与音频索引 |
| `game_catalog\objects.sqlite` | 已解包对象、贴图与外部引用索引 |
| `game_catalog\receipts.sqlite` | 每个输出的来源、大小、时间与 SHA-256 回执 |
| `game_catalog\story\single\<演出键>\` | 单场演出的 `scene.json`、`clips.csv`、`review.csv`、`audio_links.csv`、`plan.csv` 等 |
| `game_catalog\story\all\` | 全量演出导出；按 `scenes.csv` 的 `json` 列定位，注意不要混入旧版本残留文件 |
| `game_catalog\textures\` | PNG 或原始数据及 CSV 清单；文件名带 PathID 与内容摘要 |
| `game_catalog\mesh\` | 独立网格（OBJ/FBX/GLB/glTF）与导出清单 |
| `game_catalog\model\` | 按预制体组装的 GLB/glTF：网格、骨架、蒙皮、可用形态键、基础色贴图与所选动画 |
| `game_catalog\skeleton\`、`skin\` | 骨架层级/Avatar JSON、蒙皮权重与 BindPose |
| `game_catalog\animation\` | AnimationClip 曲线 JSON |
| `game_catalog\material\` | Material 参数、贴图引用、Shader 选择结果 |
| `game_catalog\blendshape\` | 原生 BlendShape JSON |
| `game_catalog\prefab\` | 预制体对象树、组件字段与引用 |
| `game_catalog\scene\` | 地图分块与关联子关卡对象树 |
| `game_catalog\animator\` | AnimatorController / OverrideController / AvatarMask |
| `game_catalog\unity\` | Unity 导入清单与骨骼动作（`unity_*.json`、`clip_*.json`） |
| `game_catalog\shader\` | Shader 字段、Pass、变体、ComputeShader 与 SPIR-V |
| `game_catalog\behaviour\` | NodeCanvas 行为树、黑板与引用 |
| `game_catalog\audio\` | Wwise 索引、事件/媒体清单、语音关联与 PCM WAV |
| `game_catalog\lip_map_Hime.json` | 薇的口型形状到动画资源映射（保留空槽） |
| `game_catalog\components.sqlite` | 全量 `components` 命令生成的脚本分类索引 |

### 6.2 在 Blender 中导入

1. `文件 → 导入 → glTF 2.0`，选择 `game_catalog\model\` 下的 `.glb` 或 `.gltf`。
2. 需要按源顶点编号查蒙皮权重时，**关闭导入选项中的“合并顶点”**；`_UNITY_VERTEX_ID` 保存源网格行号。
3. 带多段动画的模型可在动作编辑器或 NLA 中切换动作。
4. Blender 版本提示：开发期用 **5.2.5 LTS** 验证过 GLB/glTF 回读（顶点位置、顶点颜色、权重与内嵌贴图）；**4.2.0 / 4.5.0** 的内置 glTF 导入器在部分身体网格上可能报自定义属性维度错误，此时可改用 `mesh --format fbx` 或 `--format obj` 导入几何，或使用 5.2.5 LTS。
5. 组装模型包含基础色贴图与可用形态键；游戏 Shader、多 Pass 材质、脸骨表情转形态键与完整演出播放仍需后续处理。

### 6.3 在 Unity 中导入

见 [5.8 节](#58-unity-animator-与-timeline-导入)。要点：

- 只把 `tools\game_catalog\unity` 复制到 `Assets\ExAstrisKit`，不要把整个 `game_catalog` 当 Unity 工程打开；
- 安装 `com.unity.timeline` 与 `com.unity.nuget.newtonsoft-json`；
- 导入后在 `Assets\ExAstrisImported` 查看生成的控制器、Timeline、预览预制体和 `ImportReport.json`。

---

## 七、常见问题与排错

### 7.1 双击 `Start.cmd` 后窗口一闪而过 / 菜单如何退出？

- 带参数运行（如 `Start.cmd --self-test`）时不会暂停；在 PowerShell/cmd 中运行可直接看到输出与退出码。
- 交互菜单只有不带参数启动时才显示；退出选 **0**。

### 7.2 报 `WinError 5` / 拒绝访问

- 先看是否在受限沙箱、杀毒软件或禁止命名管道的环境中运行：给 `prepare` / `unpack` 加 `--jobs 1` 单进程运行。
- 检查输出目录是否可写、路径是否过长；建议改用 `D:\EA_work` 这类短路径。
- 若涉及 `--decoder` 或 `vgmstream-cli.exe`，确认文件未被阻止/隔离且来源可信。

### 7.3 `doctor` 提示缺少文件或版本不匹配

- 原始目录必须同时有 `apk\base.apk` 与 `data\files\Download\files_list.json` 及完整 `Download`。
- 不要指向单个 APK、虚拟磁盘或 Unity 工程。
- APK、Download 与已建索引必须来自同一版本；换版本请使用全新的 `--work` 并重新 `build`/`prepare`。

### 7.4 提示 `not indexed` / `stale index`

- 首次使用请先 `prepare` 或 `scan`；不要跨机器复制改动过修改时间的输出后直接信任旧索引，先重扫。
- 表格被 Excel 锁定时先关闭 Excel；查询读取上一次索引，重建主索引不会自动更新旧 CSV/对象索引。

### 7.5 `report` 报 `only 155/19500 current bundles`

`report` 需要全量扫描后的对象索引；只解了单场景时这是预期提示。需要全量报表时先执行 `unpack --all`、`scan --all`（见 5.9 节）。

### 7.6 导出 GLB / 动画面向或绑定不符

- 角色候选不要从预加载列表猜：在 `scene.json` 里按 `track_id` 连到 `tracks[].id`，只把有 `prefab`、有实际片段、未静音的轨道当作候选；`review_bindings=true` 的演出不会自动分配角色，请核对 `review.csv`。
- 每个模型的绑定结果见清单里的 `animation_attempts`；场景版与战斗版骨架路径可能不同（例如 Owl 有单独的 `P_MS_Tpose_hero_03_battle.prefab`）。
- 某些片段收在别的角色动画包里（如 `hero_05_Scene_run_idle` 位于 `hero_04` 包），需用对应模型预制体复跑。

### 7.7 WAV 导出失败

- 先确认已把官方 vgmstream r2117 Windows x64 的全部文件解到 `tools\vgmstream\dist\`，该目录下直接有 `vgmstream-cli.exe` 和配套 DLL；
- 或用 `--decoder` 指向已解压的 `vgmstream-cli.exe`；
- 只做索引时加 `--index-only`，不需要解码器。

### 7.8 中断、换版本与损坏修复

- 中断后重复同一命令即可；每个包先写相邻临时文件，完成后发布；失败记录在 `game_catalog\unpack_errors.csv`（最近一次运行）。
- 受管理输出损坏：先备份，再 `unpack --scene <键> --repair`，随后 `scan --scene <键> --force`；手工编辑过目录、换版本或来源不明时，建议换新的 `--work`。不要编辑缓存来保存作品。
- 请勿同时操作同一个输出目录。

### 7.9 已有缓存但没有原始文件

如果只有 `game_catalog\catalog.sqlite`、对象索引与标准 UnityFS 缓存（`decrypted`、`decrypted_apk`），把 `--work` 指向包含这些目录的父目录，直接执行 `scan` / `story` / `textures`，不要执行 `build` 或 `prepare`。跨机器复制导致修改时间变化时先重扫。

---

## 八、源码运行、测试与打包

普通使用者用 Release ZIP 即可，不需要本节。想阅读、修改或自行打包源码时：

```powershell
# 需要 Windows x64 与 Python 3.11 x64
py -3.11 -m pip install --no-deps -r requirements.txt
.\run_dev.cmd --self-test
.\run_dev.cmd --root D:\EA_source --work D:\EA_work doctor
```

- 仓库不提交 `runtime/`、`tools/pylibs/` 与 `SHA256SUMS.txt`；它们属于 Release 构建产物。
- `run_dev.cmd` 优先调用 `py -3.11`，否则回退 `python`；`Start.cmd` 供 Release ZIP 或已放置 `runtime/` 的目录使用。
- 打包需要**完整安装的 CPython 3.11.x x64** 与已填充的 `tools\pylibs\`：

  ```powershell
  py -3.11 tools\game_catalog\package_win.py --name ExAstrisKit-2.8-dev-win64
  # 输出 dist\ExAstrisKit-2.8-dev-win64.zip 与 .sha256
  ```

- 只运行单元测试：`py -3.11 -B -X utf8 -m unittest discover -s tools\game_catalog -p "test_*.py" -v`。

详细开发约定见 [CONTRIBUTING.md](CONTRIBUTING.md)，依赖与许可见 [requirements.txt](requirements.txt)、[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

---

## 九、合规与许可

- **非官方**：本项目与鹰角网络（Hypergryph）及《来自星尘》开发/发行方无关联、赞助或背书关系；游戏名称、商标与内容归其权利人所有。
- **不含游戏资源**：仓库与 Release 包不包含游戏本体、APK、`Download` 数据、解包后的 UnityFS、模型、贴图、音频、字幕、语音文本或截图；测试只用合成样本。
- **合法使用**：请仅对你合法获取并有权处理的游戏数据使用本工具，遵守当地法律法规与游戏用户协议；不要分发解包得到的游戏资源或衍生作品。
- **许可**：本项目自身代码与文档为 [MIT License](LICENSE)；发布包内 CPython 运行时与第三方 Python 组件适用各自许可，详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 与 [LICENSES/](LICENSES/)。
- **无担保**：工具按“现状”提供，不保证导出结果完整或适用于特定用途；请保留原始数据并自行备份。

---

## 十、术语表

| 术语 | 含义 |
|---|---|
| UnityFS / `.ab` | Unity 资源包格式；本项目输出标准 UnityFS 副本，保留原 `.ab` 路径 |
| CAB | UnityFS 内的序列化文件（`CAB-...`），对象与资源的实际容器 |
| PathID | Unity 序列化文件内对象的本地 ID；与包名/文件配合可唯一定位资源 |
| Prefab | Unity 预制体；工具可导出对象树、组件字段、引用，并据此组装角色 GLB |
| BlendShape / 形态键 | 网格顶点级形变通道；导出保留通道、帧权重与源顶点增量 |
| ACL | 压缩动画曲线格式；工具按需解码为采样/流式/常量等曲线结构 |
| SPIR-V / `.spv` | Vulkan 着色器编译产物；不是跨引擎 Shader 源码 |
| BNK / WEM | Wwise 音频库与媒体文件；WAV 导出需 vgmstream 解码 |
| NodeCanvas | 行为树插件；导出节点、连线、任务参数与黑板引用 |
| `--root` | 原始数据目录（含 `apk` 与 `data\files\Download`） |
| `--work` | 独立输出/缓存目录，存放 `decrypted`、`game_catalog` 等 |
| `--prepare` | 为某个资源自动解包并扫描其依赖；`model`/`mesh`/`unity` 等命令均可用 |
| 回执（receipt） | 记录输出包来源、大小、修改时间与 SHA-256，用于快速命中与校验 |

---

## 十一、更多文档

- [README.md](README.md)：完整功能说明、命令行示例、输出清单与限制
- [README_EN.md](README_EN.md)：English overview
- [FORMAT.md](FORMAT.md)：坐标、引用、清单、字段与导出格式约定
- [QUICK_START.txt](QUICK_START.txt)：可直接转发的一页纸快速开始
- [CHANGELOG.md](CHANGELOG.md)：版本说明
- [SECURITY.md](SECURITY.md)：安全模型、漏洞报告与 `--decoder` 使用提醒
- [CONTRIBUTING.md](CONTRIBUTING.md)：开发环境、测试与提交约定
- [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)：第三方组件与许可

如果这份指南没有覆盖你的问题，请先查看 [README.md](README.md) 的排错章节；确认是缺陷或未支持功能后，再通过 GitHub Issue 模板反馈（请勿附带游戏资源或未脱敏日志）。
