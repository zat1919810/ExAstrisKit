# 来自星尘 · 本地解包工具 ExAstrisKit

**2.8 开发版** · Windows x64 · 离线运行 · 已验证 Android 构建 `20241223213635oDdvGf`

![Platform](https://img.shields.io/badge/platform-Windows%20x64-0078D4)
![Runtime](https://img.shields.io/badge/runtime-Python%203.11.9-3776AB)
![License](https://img.shields.io/badge/license-MIT-green)

> **合规提示**：本仓库与发布包**只包含工具、源码、测试和文档**，不包含游戏本体、APK、`Download` 数据或任何解包产物（模型、贴图、音频、字幕、语音文本等）。请仅对你自行合法持有的游戏数据使用本工具；本项目与鹰角网络（Hypergryph）及《来自星尘》官方无关。详见[免责声明与合规提示](#免责声明与合规提示)。

**下载即用**：在 [Releases](../../releases) 下载 `ExAstrisKit-2.8-dev-win64.zip`（约 12.7 MB，已含精简 Python 3.11.9 运行时）及 `.sha256` 文件，完整解压后双击 **Start.cmd**。无需管理员权限，无需另装 Python。步骤见[第一次使用](#第一次使用)，命令行示例见[命令行](#命令行在解压后的目录中用-powershell)。**新手上路推荐先读 [中文使用指南与项目介绍](GUIDE.md)**（含项目介绍、菜单速查、常见任务、Blender/Unity 导入与排错）。源码运行、测试与打包见[文末说明](#源码运行测试与打包)。English overview: [README_EN.md](README_EN.md)。

适用 Windows x64，已实测 Android `20241223213635oDdvGf`。运行时随包提供。WAV 导出需要另备 vgmstream。包内有离线程序、源代码及测试，游戏输入和索引由使用者自行准备。`QUICK_START.txt` 可直接转发。

## 第一次使用

1. 完整解压，不要在压缩软件里直接启动。建议解到 `D:\EA` 一类可写短路径。先双击 **Start.cmd**，不需要管理员权限。
2. 输入或拖入原始目录，例如 `D:\EA_source`。需要下方目录结构，不能直接指向单个 APK、虚拟磁盘或 Unity 工程。`Download` 需要完整保留（**不只是 ab**）。
3. 输出目录按回车默认写到程序旁的 `work`。可另选空目录，建议短路径；不要选原包目录或其他版本已经使用的输出目录。
4. 先选 **1** 检查环境；选 **3** 后回车，试解 `C01/CS_C01_RS_08_DlgMeetMaster`。是否同时导出 PNG 可选。第一次自动建索引，不用先解全游戏。选 **4** 提取薇的场景预制体依赖和 PNG，选 **5** 出口型映射。用 **2** 可查其他演出名称。
5. 只需核验工具、还未准备游戏？运行 `Start.cmd --self-test` 或直接按两次回车，选 **9**。离线自测只用合成样本，不读游戏文件。程序校验清单检测文件损坏，不是数字签名。

```text
D:\EA_source\
  apk\base.apk
  data\files\Download\files_list.json
  data\files\Download\ab\...
  data\files\Download\...其他清单文件...
```

## 交给渲染同学的输出

| 路径（相对输出目录） | 内容 |
|---|---|
| `decrypted/`、`decrypted_apk/assets/ab/` | 分开保存两个来源的标准 UnityFS 副本，保留 `.ab` 路径。不要打平、合并同名文件或当作 Unity 工程直接打开。 |
| `game_catalog/story/single/<演出键>/scene.json` | 时间轴、相机/动作引用、角色候选、表情权重、眨眼和口型曲线、注视对象、事件。旁边还有 `clips.csv`、`review.csv`、`audio_links.csv` 和 `plan.csv` 等。 |
| `game_catalog/story/all/` | 全量模式。按 `scenes.csv` 的 `json` 列定位每个导演的文件，不要把旧版本残留文件混进来。 |
| `game_catalog/textures/` | PNG 或原始数据及清单；文件名带 PathID 和内容摘要。清单保存包名、原名、格式、色彩空间原值、采样设置及 SHA-256。 |
| `game_catalog/mesh/` | 独立网格几何文件及导出清单。支持 OBJ、FBX、GLB 和 glTF。 |
| `game_catalog/model/` | 按预制体组装的 GLB 或 glTF，内含网格、骨架、蒙皮、可用的原生形态键、基础色贴图预览及选中的骨骼动画。 |
| `game_catalog/skeleton/`、`game_catalog/skin/` | 预制体层级或 Avatar 骨架 JSON；独立蒙皮权重、骨骼槽及 BindPose JSON。 |
| `game_catalog/animation/` | 独立 AnimationClip 曲线 JSON，含 ACL、浮点采样、流式多项式、常量、内联曲线和事件。 |
| `game_catalog/material/` | 独立 Material 参数 JSON，含 Shader 和贴图引用、纹理缩放与偏移、关键字与渲染设置。 |
| `game_catalog/blendshape/` | 独立原生 BlendShape JSON，含通道、帧权重、源顶点索引与位置、法线、切线增量。 |
| `game_catalog/prefab/` | 预制体的对象树、局部和世界变换、组件槽、已解码字段及可追溯的引用。不能解码的组件保留原字节。 |
| `game_catalog/scene/` | 地图分块与关联子关卡的对象树，含玩法配置、导航、灯光、探针、烘焙贴图与后处理引用。 |
| `game_catalog/animator/` | AnimatorController 状态机、过渡、混合树，另有 AvatarMask 和 AnimatorOverrideController 数据。 |
| `game_catalog/unity/` | Unity 导入清单和骨骼动作。配合包内 Editor 脚本生成可编辑的 AnimatorController、TimelineAsset 和预览骨架。 |
| `game_catalog/shader/` | Shader 字段与 Pass、关键字和变体、ComputeShader 内核、Vulkan SPIR-V，以及压缩与解压程序段。 |
| `game_catalog/behaviour/` | NodeCanvas 行为树、连线、任务序列化参数、Unity 引用，以及已选中的 Owner 和 Blackboard。 |
| `game_catalog/audio/` | Wwise BNK、事件、媒体与中日语音关联清单。启用解码时另写 PCM WAV。 |
| `game_catalog/lip_map_Hime.json` | 薇的口型形状到动画资源的映射，保留空槽。它与按台词采样的 LipAnimCurve 不是同一张表。 |
| `game_catalog/components.sqlite` | 全量 `components` 命令生成。`classified` 视图可查包、PathID、脚本类、对象 ID 和载荷字节数。 |

**不要从预加载列表猜角色。** 在 `scene.json` 里按 `track_id` 连到 `tracks[].id`，只把有 `prefab`、有实际片段、未静音的轨道当作可用候选。`review_bindings=true` 的演出有冲突，不会自动分配角色；`review.csv` 列出待核对行。详细口径见 [FORMAT.md](FORMAT.md)。这不是运行时验证、更不代表完成了重定向或渲染。

## 命令行（在解压后的目录中用 PowerShell）

```powershell
$s = 'D:\EA_source'
$w = 'D:\EA_work'
$scene = 'C01/CS_C01_RS_08_DlgMeetMaster'
$p = 'Assets/Res/Prefabs/Characters/Hime/P_MS_Tpose_hero_01_scene.prefab'
.\Start.cmd --self-test
.\Start.cmd --root $s --work $w doctor
.\Start.cmd --root $s --work $w prepare --scene $scene --verify --png
.\Start.cmd --root $s --work $w lips --name Hime
.\Start.cmd --root $s --work $w prepare $p --png
.\Start.cmd --work $w find 'hero_01' --in objects --limit 10
.\Start.cmd --work $w textures --name 'hero_01' --raw
.\Start.cmd --work $w story --scene $scene
.\Start.cmd --root $s --work $w mesh $p --prepare --format all
.\Start.cmd --work $w skeleton $p
.\Start.cmd --work $w skin $p
.\Start.cmd --work $w mesh --name 'Mod_hero_01_scene_body_LOD1' --format glb
```

全局参数 `--root`、`--work` 放在子命令前。`Start.cmd` 未指定 `--work` 时默认 `work`；从开发目录直接运行 `python -B tools/game_catalog/catalog.py` 时兼容旧行为，默认输出到 `--root`。`--scene` 用完整演出键，资源用完整路径或包名。`find` 为字面子串，`--in` 可选 `assets/bundles/files/scenes/objects/components`。

`mesh`、`skeleton`、`skin` 对精确资源路径或包名工作。`mesh` 默认写 GLB，`--format all` 同时写四种格式。`--name` 按 Mesh 实际资源名筛选，`--id` 接受 PathID，可与包名组合定位。没有目标时，`--name` 或 `--id` 只查询当前索引。菜单 10–12 默认使用薇的场景预制体。首次从原始目录导出时用 `--prepare` 自动准备所需资源；后续可复用同一 `--work`。

导出其他角色时，用菜单 **13** 搜索内部资源名，例如 `MsBlack`、`Owl`、`BigHan`、`Skin_NPC_O2` 或 `DeerFox`，再把完整预制体路径交给菜单 **10–12**。如果指定的预制体没有直接网格，工具会查找已识别组件里写明的模型路径。以 `Skin_NPC_O2.prefab` 为例，`--prepare` 会把 `P_MS_Tpose_hero_04.prefab` 和它的依赖一并准备好。存在多套明确引用的模型时，清单会分别列出来源。Owl 的实测场景模型路径为 `Assets/Res/Prefabs/Characters/Owl/P_MS_Tpose_hero_03_scene.prefab`。给动画指定 `--rig` 时可用清单中实际的模型预制体。

`mesh` 导出独立几何。FBX 使用中性子网格槽。GLB/glTF 的 `_UNITY_VERTEX_ID` 用于将导入顶点映射回源网格行号，配合 `skin` 清单查权重。

Blender 5.2.5 LTS 的内置导入器已通过角色样本的 GLB/glTF 回读，核对了源顶点编号和顶点颜色。需要用源顶点编号查蒙皮权重时，请关闭 Blender 导入选项中的「合并顶点」。4.2.0 和 4.5.0 的内置 glTF 导入器在薇和 Owl 的身体网格上复现过自定义属性维度错误。这两个版本可用 FBX 或 OBJ 导入上述几何。

## 组装角色 GLB

菜单 **23** 按完整预制体路径组装角色。以氧的 NPC 外层预制体为例，工具会追到实际渲染模型。每套模型写一个 GLB，贴图随文件内嵌。可在 Blender 用「文件 → 导入 → glTF 2.0」打开。需要逐顶点校对时关闭「合并顶点」。

```powershell
$actor = 'Assets/Res/Prefabs/NPCs/C01/Skin_NPC_O2.prefab'
.\Start.cmd --root $s --work $w model $actor --prepare
.\Start.cmd --work $w model $actor --format gltf
.\Start.cmd --work $w model $actor --no-textures
```

组装按预制体的启用状态选择 Renderer，跳过已识别的投影、水面交互和遮挡辅助材质。每个 Mesh 的正权重影响映射到源骨骼，保留逆绑定矩阵。基础色预览沿 Renderer 材质槽查贴图，嵌入 PNG 和 UV 缩放偏移。游戏 Shader、材质多 Pass 和薇的脸骨表情转形态键仍需后续处理。源颜色、材质和完整的动画曲线数据可用各独立命令导出。

### 给模型附加动画

菜单 **23** 选好预制体后，可输入一个动画资源路径或包名。CLI 可以重复 `--animation`，把多段动作写进同一个模型。路径选择资源容器中列出的片段。要指定单个片段，在路径或包名后附 `#PathID`。同包中未被资源容器列出的片段用包名加 `#PathID` 选择。Blender 导入后可在动作编辑器或 NLA 中切换动作。

```powershell
$walk = 'Assets/ArtRes/Characters/hero_04/Animation/scene/Ani_hero_04_walk.fbx'
$idle = 'Assets/ArtRes/Characters/hero_04/Animation/scene/Ani_hero_04_idle.fbx'
.\Start.cmd --root $s --work $w model $actor --animation $walk --animation $idle --prepare

$smile = 'Assets/ArtRes/Characters/hero_01/Animation/face/Ani_hero_01_Scene_AssistMouth.fbx'
.\Start.cmd --root $s --work $w model $p --animation "${smile}#-4402618440294836172" --prepare
```

只在选中模型的预制体层级中匹配完整绑定路径，候选起点是预制体根和 Animator／Animation 所在节点。清单 `animation_attempts` 会列出每个模型的绑定结果。场景与战斗版的骨架路径可能不同，例如 Owl 有单独的 `P_MS_Tpose_hero_03_battle.prefab`。骨骼平移、旋转、缩放可以播放，Unity 的根运动提取、事件、材质与形态权重曲线、Animator 分层混合和 Timeline 仍需原运行环境或下游重建。

2.7 批测了 360 个片段的绑定和动画序列化，326 段与初选模型匹配。另有 33 段薇的片段可使用 `P_MS_Tpose_hero_01_battle.prefab`。还有一段 `hero_05_Scene_run_idle` 收在 `hero_04` 动画包中，对应 BigHan 的 `P_MS_Tpose_hero_05.prefab`。按上述模型复跑后，34 段均通过。另将 8 份组装模型中的 14 段动作导入 Blender 4.4.3 和 5.2.5，核对了起止帧、途中姿态和网格变形。

`model <确切包名> --id <Mesh PathID>` 可直接导出带原生形态键的静态 Mesh。例如对下方 C03 样本包指定 `--id '-5643396952189443245' --prepare`，可导出包含 7 个形态键的 GLB。

2.6 用无贴图组装覆盖 365 个角色相关预制体，351 个生成了共 358 个模型，其余 14 个尚未定位到网格。另取 16 份 GLB/glTF 实跑 Blender 4.2.0、4.5.0 和 5.2.5，核对了顶点位置和权重、骨骼移动后的变形、内嵌贴图，以及 C03 样本的 7 个形态键。样本包括薇、氧、Owl、MsBlack 的四个变体，以及 NPC、敌人、动物和无人机。

## 独立导出动画与材质

菜单 **14** 导出动画，**15** 导出材质。回车可选薇的步行和丝带材质。动画可另外指定骨架资源，映射基于实际 CRC32 路径。两项也支持确切包名加 `--id`，或对当前索引使用 `--name`。

```powershell
$a = 'Assets/ArtRes/Characters/hero_01/Animation/scene/Ani_hero_01_walk.fbx'
$m = 'Assets/ArtRes/Characters/hero_01/Materials/M_hero_01_1_Ribbon.mat'
.\Start.cmd --root $s --work $w animation $a --rig $p --prepare
.\Start.cmd --root $s --work $w material $m --prepare
```

动画输出保存 Unity 坐标与原始曲线时间结构，保留未解析的绑定哈希。输出格式为 JSON，需要下游自行评估或导入。材质输出保存原序列化参数，贴图另用 `textures`。存在多个 Shader CAB 候选或目标未索引时，JSON 保留原引用及状态。

## 原生 BlendShape

菜单 **16** 默认检查 C03 日落特效包。全查该版本索引中的 15,085 个 Mesh，在这一个包里找到 5 个同名 `Mod_silver_Mod_silver`，每个有 7 条通道和 7 帧。可按包名和 PathID 精确选其中一个，或省略 `--id` 检查包内 Mesh。传入 `.prefab` 路径时沿用网格导出的预制体选取规则。上述 C03 样例请用包名选择。

```powershell
$b = 'assets/res/prefabs/effect/scene/cutsceneeffect/c03_effect/cs_c03_tw_01_sungoesout/p_scene_sungoesout03.prefab.ab'
.\Start.cmd --root $s --work $w blendshape $b --prepare --id '-5643396952189443245'
.\Start.cmd --root $s --work $w blendshape $p --prepare
```

已有索引时，也可用 `blendshape --name Mod_silver` 搜索已扫描的 Mesh。无原生数据的网格记在清单的 `skipped` 中。增量使用 Unity 坐标和源顶点索引，可独立读取。

## 预制体与组件

菜单 **17** 回车选薇的场景预制体，也可输入完整预制体路径或包名。首次执行可加 `--prepare`。

```powershell
.\Start.cmd --root $s --work $w prefab $p --prepare
```

组件按原始槽位顺序导出。`decoded` 为已读取序列化字段，`partial` 为部分字段连同原始字节，`raw` 仅保留原始记录及可读的头部，`unavailable` 只保留组件引用。普通薇与 UQ 样例各有 516 个节点、558 个已解码组件及 15 个原始组件。C03 日落样例的 25 个组件全部解码，其中有 8 个 ParticleSystem 和 8 个 ParticleSystemRenderer。输出包含粒子模块、曲线、渐变、子发射器及 Renderer 网格引用等实际序列化字段。支持 BoxCollider、CapsuleCollider、SphereCollider、MeshCollider 和常见 Renderer，以及部分 MagicaCloth 骨布料、骨弹簧和风场字段。任意自定义脚本或特殊组件布局的覆盖仍有限。

## 地图、控制器、Shader 和行为树

菜单 **18–21** 可分别导出以下四类。回车使用随菜单列出的样例。有现成缓存时可选确切资源路径或包名。`scene --include` 可重复指定要补充的关联资源。全量扫描后可用 `animator --all`、`shader --all` 按已扫描索引批量导出。

```powershell
$chunk = 'Assets/Res/Maps/C01/Chunks/C01_CentralMine_Plaza.prefab'
$controller = 'Assets/ArtRes/Characters/hero_01/AC_Hero_01_Scene.controller'
.\Start.cmd --root $s --work $w scene $chunk --prepare
.\Start.cmd --root $s --work $w animator $controller --prepare
.\Start.cmd --root $s --work $w shader --builtin
.\Start.cmd --root $s --work $w behaviour assets/res/scriptableobjects/ai.ab --prepare
```

Plaza 与 Village 地图样例分别导出了 6 个根、205 个节点和 8 个根、8,679 个节点。各分块保留原有根节点和空间坐标。探针与部分后处理组件仍可能保留原始字段或字节。已核对 344 项控制器相关对象、137 棵 AI 包行为树、5,606 项资源包 Shader 相关对象及 45 项 APK 内置 Shader 相关对象。Shader 的 `.spv` 是编译后的 Vulkan 程序。Animator 和 NodeCanvas 保存静态序列化数据，实际转场、任务执行和游戏内渲染需由原运行环境核对。

## 导入 Unity Animator 和 Timeline

用菜单 **24**，或分别指定控制器与它的骨架预制体、完整演出键。下面的 Animator 样例使用 Owl。

```powershell
$owl = 'Assets/Res/Prefabs/Characters/Owl/P_MS_Tpose_hero_03_scene.prefab'
$ac = 'Assets/ArtRes/Characters/hero_03/AC_Hero_03_Scene.controller'
.\Start.cmd --root $s --work $w unity --controller $ac --rig $owl --prepare
.\Start.cmd --root $s --work $w unity --scene 'C03/CS_C03_TW_01_SunGoesOut' --prepare
```

在 Unity 工程安装 Timeline（`com.unity.timeline`）和 Newtonsoft Json（`com.unity.nuget.newtonsoft-json`），再将包内的 `tools/game_catalog/unity` 整个复制到工程 `Assets/ExAstrisKit`。打开 **Tools → ExAstris Kit → Import Animator or Timeline**，选择导出命令打印的 `unity_*.json`。它引用的 `clip_*.json` 要放在同一目录。导入器会在 `Assets/ExAstrisImported` 创建新目录，保存资源、`Source.json` 和 `ImportReport.json`。已在 Unity 编辑器 `6000.6.7f1` 实测。

- Animator 生成 `.controller`、`.anim` 和骨架 `.prefab`。可在 Animator 窗口检查参数默认值、嵌套状态机、混合树、条件、转场与层设置。把控制器挂到同路径骨架的 Animator 就能使用已重建动作。
- Timeline 生成 `.playable` 和 `_Preview.prefab`。把预览预制体拖入场景并选中 PlayableDirector，可查看原轨道顺序、片段时间、裁剪、速度、混合和已定位骨架上的动画。原生 AvatarMask 随动画轨导入。激活轨可在 Unity 内指定对象，游戏专用轨道以保留起止时间的引用片段呈现。
- 预览骨架包含层级和变换。网格可用菜单 **23** 另导，再绑定到相同的轨道。游戏脚本、Wwise、口型与特效行为留在 `Source.json`。`animation_attempts` 记录未解析路径、其他属性曲线和导入缺口。

## 从材质定位原 Shader

菜单 **15** 支持指定 `full`、`hq-taau-on`、`hq-taau-off`，以及对应的 `mq`、`lq` 画质。下面从材料指针出发选择 HQ + TAAU 版。原材质 JSON、选中 Shader、压缩段、解压段和 SPIR-V 保存在 `game_catalog/material/`。

```powershell
.\Start.cmd --root $s --work $w material $m --shader-profile hq-taau-on --prepare
```

角色 Shader 的七套包复用同一个 CAB。工具按明确选择的包、CAB 和 Shader PathID 核对引用。材质清单的 `shader_selection` 记录选择结果，Shader JSON 的 `vulkan.passes` 连接 Pass 与其编译变体，供移植参数、关键字和渲染状态时使用。Windows Unity 的 Vulkan 实测拒绝加载 Android 原包，在桌面项目渲染仍需移植 ShaderLab/HLSL 和配套管线。

## Wwise 音频

菜单 **22** 回车生成全量索引。可以按确切库名、事件名、媒体名或 ID 导出，或用 `--language` 选 `Chinese`、`Japanese`、`SFX`。直接读取 APK 中的 BNK 和 WEM，无需先解 UnityFS。当前验证数据含 209 个 BNK、2,521 条事件、14,081 条媒体记录及 5,379 条外部语音表记录。13,853 条完整媒体已做过 WAV 转换，其余 228 条预取记录指向对应的完整流。

仅索引可直接运行。需要 WAV 时，可把官方 **vgmstream r2117 Windows x64** ZIP 的全部文件解到工具目录下的 `tools\vgmstream\dist\`，使该目录直接含 `vgmstream-cli.exe` 和配套 DLL。也可用 `--decoder` 指定已解压的 EXE 路径。官方发布页为 <https://github.com/vgmstream/vgmstream/releases/tag/r2117>。

```powershell
.\Start.cmd --root $s --work $w audio --all --index-only
.\Start.cmd --root $s --work $w audio --event 'Play_Roy_Ext' --language Chinese --index-only
.\Start.cmd --root $s --work $w audio --media 'CG_C00_TA_Main_EntertheGame_008' --language Chinese
```

事件清单保留 Bank 元数据、事件动作、媒体位置、外部语音候选和未映射项。同一播放事件可关联多句语音。当前直接音频输出为 PCM WAV。全量 WAV 另需预留空间。

## 全量模式（菜单 7 或以下命令）

本版本输出 UnityFS 约 7.48 GB，连同索引至少预留 **10 GiB**，不含输入和额外 PNG。原文件与索引可能很大，路径尽量短。`--jobs` 默认 2，范围 1–8，内存不足用 1；首次解包只对选中原包核对 MD5，`build --verify` 才核对整个文件清单。`--skills` 需要解出的 `assets/data/skill.ab`。

```powershell
.\Start.cmd --root $s --work $w build
.\Start.cmd --root $s --work $w unpack --all --jobs 4 --verify
.\Start.cmd --work $w scan --all
.\Start.cmd --root $s --work $w build --skills --verify
.\Start.cmd --work $w report
.\Start.cmd --work $w timelines
.\Start.cmd --work $w components
.\Start.cmd --work $w find 'FaceTrack' --in components --limit 3
.\Start.cmd --work $w story --all
.\Start.cmd --root $s --work $w lips
```

`plan --scene <键>` 列依赖，`unpack` 写标准包，`scan` 建对象表，`story` 导出片段。`timelines` 生成静态槽位报表。全量分析命令要求全量扫描。部分解包时用 `prepare`、`find`、`story --scene`、`textures`。演出计划列出音频库来源，音频另用 `audio`。菜单 7 生成基础全库缓存、索引和演出报表，其余专用导出可按需运行。

## 中断、换版本与排错

- 中断后重复同一命令。每个包写入相邻临时文件，完成后再发布；失败记录见 `game_catalog/unpack_errors.csv`（最近一次运行）。不改 APK 和 Download。每 100 个结果提交一次凭据，中断后未登记但相同的文件会重新对比。索引和报表属于工具输出，重跑会更新同名文件。请勿同时操作同一输出目录。
- `unpack --cached --check`（菜单 8）只核验本版登记过的包；`unpack --all --check` 核对全量输出，不创建/替换 `.ab`；未全量提取时用 `unpack --scene <键> --check`。旧缓存没有凭据时需要 `--root` 并重建对比。默认快速命中依赖 MD5 记录、文件大小和修改时间。`--verify` 强制按 SHA-256 检查输出，**不重新读取命中包的原始数据**。检查源用 `build --verify`。
- 受管理文件损坏：先备份，再 `unpack --scene <键> --repair`，之后 `scan --scene <键> --force`。`--repair` 不替换无凭据且内容不同的文件。手工编辑过目录、换版本或文件来源不明时最好用新的 `--work`。不要编辑缓存来保存自己的作品。
- “not indexed / stale index”：重新 `prepare` 或 `scan`。表格正被 Excel 锁定时先关掉它。查询读上一次索引；重建主索引不会自动更新之前的 CSV 或对象索引。`doctor` 检查环境、已有数据库与文件夹，不替代全量哈希验证。
- 已有 `game_catalog/catalog.sqlite` 与标准 UnityFS 缓存、无原始文件时：用 `--work` 指向包含这些目录的父目录，直接执行 `scan` / `story` / `textures`，不要执行 `build` 或 `prepare`。跨机器复制导致修改时间变化时先重扫。
- 本工具只实现该版本的归档布局；对其他格式明确失败，不尝试猜测覆盖。离线发行包只携带本工具实际使用的运行时组件；不提供通用 Python 环境。第三方说明在 `THIRD_PARTY.txt` 和各组件的许可文件。

## 源码运行、测试与打包

发布 ZIP 已内置运行时与依赖，普通用户无需阅读本节。仓库源码**不提交** `runtime/`、`tools/pylibs/` 与 `SHA256SUMS.txt`（它们属于 Release 构建产物）；运行时二进制与许可文本见 [LICENSES/](LICENSES/) 和 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

### 从源码运行

需要 Windows x64 与 **Python 3.11 x64**（发布包使用 3.11.9 精简运行时）。先安装固定版本的依赖：

```powershell
py -3.11 -m pip install --no-deps -r requirements.txt
.\run_dev.cmd --self-test
.\run_dev.cmd --root D:\EA_source --work D:\EA_work doctor
```

`run_dev.cmd` 会优先调用 `py -3.11`，否则回退到 PATH 中的 `python`。也可以直接运行：

```powershell
py -3.11 -B -X utf8 tools\game_catalog\launch.py --self-test
py -3.11 -B -X utf8 tools\game_catalog\launch.py --root D:\EA_source --work D:\EA_work prepare --scene C01/CS_C01_RS_08_DlgMeetMaster --jobs 1
```

说明：

- `requirements.txt` 固定了发布包 `tools/pylibs/` 中实际使用的 10 个发行包；加 `--no-deps` 可避免拉入未随包分发的可选依赖（如编码器扩展）。版本或解释器不一致时，请优先使用 Release ZIP 或按 `tools/pylibs/` 中的版本核对。
- 源码检出目录没有 `runtime/`，请使用 `run_dev.cmd` 或上述 Python 命令；根目录的 `Start.cmd` 供 Release ZIP（或已放置 `runtime/` 的目录）使用。
- 在受限环境（例如禁止命名管道的沙箱）中，`ProcessPoolExecutor` 可能报 `WinError 5`；给 `prepare` / `unpack` 加 `--jobs 1` 即可单进程运行。普通桌面环境无需此参数。

### 离线测试

```powershell
py -3.11 -B -X utf8 tools\game_catalog\launch.py --self-test
# 或只运行单元测试：
py -3.11 -B -X utf8 -m unittest discover -s tools\game_catalog -p "test_*.py" -v
```

自测不读取游戏文件。在 Release ZIP 中，`--self-test` 先核对 `SHA256SUMS.txt` 中登记的全部文件（2.8 初始发布包为 404 个），再运行 54 个基于合成样本的单元测试；在源码检出目录中没有 `SHA256SUMS.txt`，因此只运行单元测试。当前 54 个测试覆盖归档重写、路径校验、清单与索引、资源字段、网格/动画/材质/贴图与角色组装，全部通过且无跳过。

### 构建 Windows 发布包

`tools/game_catalog/package_win.py` 从**完整安装的 CPython 3.11 x64**（`sys.base_prefix`）收集精简运行时，并打包白名单内的源码、测试、Unity 脚本、文档与许可文件。构建前需要：

1. Windows x64 上已安装完整 CPython 3.11.x x64（自动构建使用 3.11.9）；
2. 仓库根存在 `tools/pylibs/`：可从已发布 ZIP 解出，或按 `requirements.txt` 安装到该目录；
3. 工作区干净，版本号与 `--name` 一致。

```powershell
py -3.11 tools\game_catalog\package_win.py --name ExAstrisKit-2.8-dev-win64
# 输出：dist\ExAstrisKit-2.8-dev-win64.zip 与同名 .sha256
```

脚本会生成 ZIP 内的 `SHA256SUMS.txt`、`.sha256` 校验文件，并做 ZIP 完整性检查。发布前请在干净的 Windows 环境解压 ZIP，运行 `Start.cmd --self-test`（应显示“程序包校验通过：… 个文件”与 54 个测试通过），再按[第一次使用](#第一次使用)做一次真实游戏数据冒烟测试。`dist/`、`delivery/` 与 `SHA256SUMS.txt` 已被 `.gitignore` 忽略。

### 仓库结构

```text
ExAstrisKit/
├─ README.md / README_EN.md / GUIDE.md / QUICK_START.txt / FORMAT.md
├─ Start.cmd                  # 发布包入口（需 runtime/）
├─ run_dev.cmd                # 源码检出入口（需 Python 3.11）
├─ requirements.txt           # 10 个固定版本依赖
├─ LICENSE / THIRD_PARTY_NOTICES.md / LICENSES/ / THIRD_PARTY.txt
├─ tools/game_catalog/        # 39 个 Python 模块（含 4 个测试文件）
│  ├─ launch.py / catalog.py  # 交互菜单与 CLI
│  ├─ test_*.py               # 54 个离线测试
│  ├─ unity/                  # Unity Editor 导入脚本（.cs）
│  └─ package_win.py          # Windows 发布包构建脚本
└─ .github/                   # CI、Issue 模板与 PR 模板
```

## 免责声明与合规提示

- **非官方项目**：ExAstrisKit 是独立的第三方工具，与鹰角网络（Hypergryph）及《来自星尘》开发/发行方无任何关联、赞助或背书关系。《来自星尘》及相关名称、商标、游戏内容归其权利人所有。
- **不含游戏资源**：本仓库与发布包不包含游戏本体、APK、`Download` 资源、解包后的 UnityFS、模型、贴图、音频、字幕、语音文本或任何游戏截图。文档中的资源路径、角色代号与统计数字仅用于说明格式与用法；测试全部使用合成样本。
- **合法使用**：请仅对你合法获取并有权处理的游戏数据使用本工具，遵守所在地区法律法规与游戏用户协议。请勿用本工具绕过付费、账号或在线服务限制，也不要分发解包得到的游戏资源或衍生作品。因使用本工具产生的任何法律责任由使用者自行承担。
- **无担保**：本工具按“现状”提供，不保证导出结果完整、准确或适用于特定用途；请保留原始游戏数据并自行备份。详见 [LICENSE](LICENSE)。
- **权利人反馈**：如权利人认为本仓库或发布包中的内容侵犯其权益，请通过 GitHub Issue 联系维护者，我们会在核实后及时处理。

## 许可与致谢

本项目自身代码与文档以 [MIT License](LICENSE) 发布。发布包内捆绑的 CPython 运行时与第三方 Python 组件适用各自许可；详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 与 [LICENSES/](LICENSES/)。

感谢 UnityPy、astc-encoder-py、texture2ddecoder、python-lz4、Pillow、Brotli、fsspec、attrs、archspec、tpk_ar、vgmstream 等开源项目的作者与维护者。
