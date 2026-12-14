# 导出结构 v1 · 2.8 开发版

## 身份与时间

- 文件中的对象以 `(bundle, id)` 定位。JSON 以字符串保存 64 位 PathID；CSV 在 Excel 中请把 ID 当文本导入。不同包的 PathID 可以相同，7 个着色器包也共用 CAB。遇到不唯一的跨包 CAB，程序拒绝静默取第一条。
- 一个导演一个 JSON。相同 Timeline 可由不同预制体引用，导演的绑定和 exposed references 不应合并。跨导演去重片段时用 `timeline_bundle + timeline_id + uid`，其中 `uid = track_id:序号`。`clips` 按开始时间排序，原顺序保存在 `ordinal`。`tracks[].clips` 是 uid 列表。
- `settings.fps` 来自资源，秒是主时间单位，`start_frame`、`end_frame` 保留小数，不四舍五入、不把结束帧当最后一个包含的帧。片段内未考虑循环/外推时，局部时间 = `(时间 - start) * speed + clip_in`。`duration_mode=1` 取固定长度，`0` 由片段等计算。`last_clip_end` 只是片段最大结束时间。
- 保留 `ease_*`、`blend_*`、`mix_in/out`、`pre/post_mode` 与外推时间，`-1` 未擅自改成零；无穷值写成 `+inf` 或 `-inf` 字符串。曲线键按 `curve_fields` 排列：时间、值、进入斜率、离开斜率、加权模式、进入权重、离开权重。不裁负时间，不代做插值或单位转换。`AnimationTrack.animation.infinite_clip` 与普通片段分别保存，`curves`、`animation` 指针不等于已解码的骨骼关键帧。

## 角色与事件

- `static_targets`：原始导演非空键的静态值，可能为空。`bindings`：从 CutSceneInfo.infoList 读取的 EffectAuxiliaryInfoEx，含原始索引、类型、预制体、实例、挂点、局部变换。`output` 使用有 MarkerTrack 时先放该轨、其余根轨与子轨深度优先的序列，不把 GroupTrack 及 AnimationTrack 的子动画层计为独立输出。该顺序是静态数据交叉验证的解释，不是运行时跟踪。
- `compatible` 同时要求索引有效且唯一、轨道类别相容、没有静态目标冲突、在 preload 中、关键角色轨道的空标记与片段一致，且同导演无结构冲突。只有这些轨道写 `prefab`。`inherited_prefab` 只是动画子层父级推导。`not_preloaded` 单独隔离，不让它阻塞同导演其他角色。`review_scene`、`also_static`、`type_conflict`、`empty_conflict` 等均只留候选。**严禁直接把所有 `bindings[].prefab` 当成已确认角色。**
- `FaceClip.data` 分别含 `brows`、`eyes`、`mouth`、基础动画与权重。数组长度随角色而变，不按固定索引猜表情名。`BlinkClip` 含 eye_close 曲线，`EyeDartClip` 含眼动范围和自定义曲线；`LookAtClip.target` 保存 exposed key、来源和对应对象。注视目标不是注视者。
- `LipClip.data.lip_curves.curve_id` 指向同文件 `lip_curves` 下原始通道数组。空引用保留 null，不填零。`lip_map` 按角色、层号、N/H/S 槽位列出 AnimationClip 引用；不要直接把 4/6 通道当成 15 个动画的权重，尚未验证混合器。`lips` 独立选包，不要求预制体依赖自动包含该映射。
- `audio_links` 在同一导演范围内按 `AudioClip.event` 与 `SubtitileClip.key` 或被引用的口型曲线名**完全相同**连接。`offset` 是另一片段开始时间减音频事件开始时间，`overlap` 是正重叠秒数，`unique` 表示该键两边各出现一次。重名保留所有候选；即使唯一且重叠也不能证明 Wwise 播放或实际同步。`Subtitile` 是原资源的拼写。
- `markers` 只含被轨道和 CutSceneInfo 标记列表引用的对象，按资源身份合并，保留来源和数值代码，不把同包中无引用的对象算作会播放。`warnings` 单独记录空引用。相机、后处理和自定义行为不是全字段反序列化，未执行任何脚本。

## 材质与贴图

PNG 输出第 0 级 mip，按 UnityPy 的常用图像方向上下翻转一次。不做曝光、LUT、gamma、法线重建或通道混合。`color_space`、`wrap_*` 为原包字段数值。RGBAHalf 的 PNG 为截取到 [0,1] 后量化的 8 位预览；要保留完整半浮点数、压缩块、原方向和 mip 链，使用 `textures --raw` 和 CSV，`.bin` 不是自带头部的通用图片。16 个零尺寸字体占位不导出。`components.sqlite` 的脚本分类只读取组件头，不解释私有逻辑；null_script 是脚本指针为空，非整包失败。

## 网格、骨架、蒙皮导出

2.1 新增三个独立命令。`mesh` 写几何文件，`skeleton` 写预制体层级或 Avatar 骨架，`skin` 写顶点蒙皮权重、骨骼槽和 BindPose。三类输出不会自动相互组装。

### 资源身份与清单

- 对象身份为 `(bundle, id)`，JSON 中的 64 位 PathID 保存为字符串。名称仅作筛选和显示字段。`--id` 可与确切包名组合；仅按 PathID 或名称跨包合并会产生歧义。
- 完整资源路径通过 AssetBundle 的 `m_Container` 解析。预制体优先按层级上的 Renderer 引用枚举实际网格。没有直接网格时，可从 `EntityComp_CharacterMeshCtrl` 和 `Entity_Animal` 已序列化的字符串读取模型预制体路径，并按目录索引精确解析一层引用。多个 Renderer 引用同一 Mesh 时，网格文件只写一份，所有 Renderer 引用保存在清单中。
- `model_links` 记录模型资源路径、目标包、源预制体、组件 PathID、原字段偏移以及解析状态。`--prepare` 会将已收录模型包及其依赖加入准备计划。存在多个路径时导出各明确引用的模型。`skeleton` 保留原预制体层级，并各自导出链接模型的骨架。
- 文件写入 `game_catalog/mesh/`、`game_catalog/skeleton/`、`game_catalog/skin/`。清单的 `schema` 为 `ea.model_export.v1`，含命令、目标、游戏版本、导出条目、空网格槽、跳过项、警告和错误。每个文件条目保存相对文件名、SHA-256 和字节数。输出按内容摘要命名，内容冲突会报错。
- `mesh` 默认格式为 `glb`。格式可选 `obj`、`fbx`、`glb`、`gltf` 或 `all`。`--name` 筛选 Mesh 实际资源名，不筛 Renderer 或 Transform 名称。无目标时，`--name` 或 `--id` 查询当前已扫描对象。

### 网格坐标和格式

- 网格位置、法线和切线转换到右手系，Unity 的 Z 轴取反。三角面绕序反转一次。蒙皮 JSON 和骨架 JSON 仍处于 Unity 原始空间。
- OBJ 写法保留法线和 UV0，不写更高 UV 通道。FBX 为二进制 7.4，保留三角面、法线、多套 UV 和中性子网格槽，不包含游戏材质或纹理。GLB 与 glTF 保留多套 UV、`_UNITY_COLOR` 顶点数据和 `extras.unitySubMesh` 子网格槽；UV 的 V 分量转换为 `1-v`。
- GLB 与 glTF 的顶点属性 `_UNITY_VERTEX_ID` 为 `FLOAT` / `SCALAR`，保存源 Mesh 顶点行号 `0…N−1`。导入器可能拆分或重排顶点时，可按此值回查 `skin` JSON 的同一源行。顶点数超出 float32 可连续精确表示的范围时，导出会报错。
- OBJ 和 GLB/glTF 可表示线与点。FBX 只接受多边形网格。`mesh` 输出几何，组装使用 `model`。
- 四种格式保留同一子网格内的重复三角面，清单的 `triangles` 按导出文件记录。Blender 5.2.5 导入时可能去重。
- Blender 4.2.0 和 4.5.0 的内置 glTF 导入器在同时包含 `_UNITY_VERTEX_ID` 与 `_UNITY_COLOR` 的部分网格上会抛出自定义属性数组维度错误。5.2.5 LTS 的内置导入器已回读通过这两个属性，关闭「合并顶点」时可按源顶点编号核对位置和颜色。

### `ea.skeleton.v1`

- `space` 为 `Unity`，四元数顺序为 `xyzw`。每个节点保存局部 `position`、`rotation`、`scale` 和按行存储的 4×4 `world_matrix`。世界矩阵按父矩阵乘局部矩阵计算。
- 预制体节点使用 Transform PathID 字符串 `id`，并保存所属 GameObject、父节点和子节点。`renderers` 保存选中预制体中的 MeshFilter 与 SkinnedMeshRenderer 实际引用。SkinnedMeshRenderer 的 `bones` 顺序对应该 Renderer 的骨骼槽顺序。
- Avatar 节点使用从零开始的数组 `index`，并保留原始 `hash`、可解析的 `path`、候选路径和可用的 `default_local`。Avatar 的 `index` 与预制体 Transform PathID 不是同一编号空间。
- 预制体完整节点树不代表每个节点都是变形骨骼。当前导出只记录结构与引用，不重建动画器或自动绑定。

### `ea.skin.v1`

- `joint_indices[v][k]` 与 `weights[v][k]` 对应第 `v` 个源顶点的第 `k` 个影响。索引 `j` 指向当前 Mesh 的局部骨骼槽，可在同一条目中查 `bind_poses[j]`、`bone_name_hashes[j]`，以及 `renderers[r].bones[j]`。
- BindPose 是 Unity 原始逆绑定矩阵，按行存储 4×4 矩阵，不要再求逆。`root_bone_hash` 和 `bone_name_hashes` 保留原始名称哈希。
- `weight_source` 标记 `channels`、`packed`、`implicit_unit_weight` 或 `implicit_single_bind` 来源。权重按原值保存，不强制归一化。零权重影响槽可能带无效索引，读取时应先判断权重是否大于零。
- `used_slots` 只列至少有一个正权重顶点使用的槽。`max_weight_sum_error` 是源顶点权重和与 1 的最大绝对差。当前实现最多读取每顶点 1–4 个影响，非空的可变骨骼数量数据会明确报错。
- Renderer 槽数与 BindPose 数量不同，或有正权重的槽无法定位骨骼时，清单记录 Renderer ID、两个槽数和 `missing_weighted_slots`。导出保留源数据。
- 直接指定 `.mesh` 或使用全局 Mesh 筛选时，没有 Renderer 上下文，`renderers` 可以为空。指定 `.prefab` 时会附上真实 Renderer 与骨骼引用。没有 BindPose 且没有蒙皮通道的网格记录为跳过项；发现权重或骨骼通道但缺少 BindPose 时会报错。普通预制体中跳过的 `Cube`、`geo1` 已确认没有蒙皮通道。其他此类资源尚未全库检查。

### 当前验证范围

2.5 在 365 个角色相关预制体中定位并读出 351 个预制体的网格和蒙皮，共 469 个不同 Mesh，均通过 OBJ、FBX、GLB、glTF 生成测试。便携包实跑 10 个目标，得到 76 条网格导出记录，涉及 68 个不同 Mesh。Blender 5.2.5 完成四种格式共 304 次样例回读。比较了四种格式的文件索引和导入面数，并按 `_UNITY_VERTEX_ID` 核对 GLB/glTF 的面、绕序、位置和顶点色。离线模型单元测试使用合成数据。

### 组装模型 `model`

- `game_catalog/model/` 每个选中预制体根写一份 GLB 或嵌入数据的 glTF。通过已知组件链接到多个模型时分别写文件。清单的 `parts` 保存源 Renderer、Transform、Mesh、材质槽与对应 glTF 节点号。
- 源层级写成 glTF TRS，静态网格接在原 Transform 下。蒙皮网格由关节世界矩阵驱动，节点保存源 Transform 引用。逆绑定矩阵先反射 Z 轴，再按列写入 `inverseBindMatrices`。正权重骨骼槽按 Renderer 映射并重新编号，权重逐顶点归一化。目前支持源数据每顶点最多 4 个影响。无有效 Transform 的正权重槽会报错。
- `JOINTS_0` 为 `UNSIGNED_SHORT` / `VEC4`，`WEIGHTS_0` 为 `FLOAT` / `VEC4`。原生 BlendShape 每帧写一个 morph target，名称、通道、帧号与原始帧权重见 `extras.unityBlendShapeFrames`。序列化默认权重按帧区间插值。位置和可用的法线、切线增量反射 Z。
- 保留 `_UNITY_VERTEX_ID` 以回查源顶点。组装模式只写一个自定义顶点属性以兼容旧 Blender，完整源顶点色见 `mesh` 的独立 GLB/glTF。材质预览使用已识别的基础色槽和 UV，附原 Shader 与贴图引用。`--no-textures` 仅关闭内嵌 PNG。
- 启用状态、空槽和辅助网格的处理见清单 `skipped`、`empty_mesh_slots`。额外材质 Pass、纹理解码失败和骨骼槽数量差异见 `warnings`。无法组装的 Renderer 写进 `errors`，同一预制体已完成的部分仍可检查。
- `--animation` 选择确切路径或包内的 AnimationClip，末尾可附 `#PathID`。目标层级的完整相对路径参与 CRC32 匹配，空路径指向候选根。含同名路径或 CRC32 冲突的哈希视为有歧义。每段动画需要唯一一个能解析全部 Transform 路径的候选根。多套模型分别匹配。
- 稠密曲线按源帧时间导出，裁剪到 `start`／`stop`。流式曲线按原多项式计算，保留源键时刻，连续段以最高源采样率的两倍采样，至少 60 Hz，帧间以线性模式播放。仅由平段组成的流式轨道用 `STEP`。常量轨道保留起止点，零时长片段只写时间零的键。
- 平移反射 Z。四元数按 xyzw 写出，反射后归一化并令相邻键保持半球连续。Euler 曲线按源顺序转四元数。播放时间从零起算，原时间范围、采样率、循环标识和片段身份保存在动画 `extras`。
- `animation_attempts` 记录每套模型的片段绑定结果。`other_bindings` 按 `class_id:custom_type` 统计未转换的通道，旁边记录内联曲线和事件数量。没有任何模型成功附加的片段会令命令报告失败，仍可检查已导出的模型。内联 Transform、Animator 参数、根运动相关数据、材质、形态权重和 PPtr 的原始记录见独立 `animation` 导出。

## 动画与材质导出

- `animation` 和 `material` 各写一个对象一份 JSON，清单为 `ea.asset_export.v1`。确切资源路径用 `m_Container` 选择对象。要取同包中未由该路径直接指向的对象，用确切包名加 `--id`。每个文件的相对文件名、字节数和 SHA-256 见清单。
- 指针记录保留 `file_id`、字符串 `path_id`，外部指针也保留原始 `external` 和 `cab`。`status` 为 `null`、`local`、`indexed`、`unindexed_cab`、`ambiguous_cab`、`missing_object` 或 `invalid_file_id`。`indexed` 表示当前索引能定位对象。尚无唯一候选时沿用原始引用。
- `ea.material.v1` 的 `fields` 保留完整 TypeTree 字段、数组顺序、重复键、纹理 PPtr / tiling / offset，以及序列化的浮点、颜色、关键字、渲染队列、标签和禁用 Pass 等。浮点直接取源 float32 读值，确认有序列化数据才输出。
- `ea.animation.v1` 的 `bindings` 按源顺序保存。每条的 `storage`、`offset` 和 `dimension` 指向同一存储段的连续分量。属性保留数值 ID、脚本和路径哈希；`path` 为完整相对路径或 `null`，根路径为空字符串。可用 `--rig` 指定一个 Avatar 或预制体查路径。
- `dense.samples` 按帧排列。第 `i` 帧的秒数是 `dense.begin + i / dense.rate`。ACL 16 位按 `(u16 - 32768) / 32767 * factor` 解码；旋转因子为 1，分量顺序为 xyzw，保留解量化分量。ACL type 0 保存直接读取的浮点帧。全部存储帧都保留，以片段 `start` / `stop` 作为播放范围。
- `streamed[offset]` 是该分量的原键列表，每键为 `[t,c0,c1,c2,c3]`。对普通键，以 `x = 查询时间 - t` 计算 `((c0*x+c1)*x+c2)*x+c3`。首帧可能是起始哨兵，末尾无键的无穷哨兵不写。常量在 `constant` 按分量排列。`inline_curves` 保存存在的 TypeTree 曲线，`events` 与 `pptr_mapping` 独立保存原记录。无限值以字符串表示。
- 独立曲线解码曾覆盖角色资源目录下 2,406 个片段，并用对应骨架核对 8 个样例的绑定。可直接在 Blender 播放的骨骼动画见上面的 `model --animation`。对象引用曲线的运行时采样仍待核对。

## 原生 BlendShape

- `blendshape` 写一网格一份 `ea.blendshape.v1`。`mesh.bundle` 与字符串 `mesh.id` 共同标识源 Mesh。网格、预制体和同包对象的选取规则沿用 `mesh`。以预制体为目标时，`renderers` 保存匹配该网格的 Renderer 引用。
- `channels`、`frames`、`deltas` 都保持原始数组顺序。通道保留 `name` 和 `name_hash`，用 `first_frame` 与 `frame_count` 引用 `frames`。每帧的 `weight` 直接取 `fullWeights`，原值 `100` 保留为 `100`。`first_delta` 与 `delta_count` 引用 `deltas`。
- `deltas[].vertex_index` 是原始 Mesh 顶点行号。位置、法线和切线增量为 Unity 空间的 `[x, y, z]`，帧上的 `has_normals` 与 `has_tangents` 表示源标记。下游应用到经过坐标转换的几何时，增量需要对应的坐标转换和顶点映射。
- 四个原生数组都为空时清单记为 `no_native_blendshapes`。范围越界或帧权重数不一致会记为错误。此命令只读取 Mesh 上序列化的形变和索引，不从骨骼动作推导形变。OBJ、FBX、GLB、glTF 的独立网格输出仍含几何数据。

## 预制体与组件

- `prefab` 写一棵所选对象树一份 `ea.prefab.v1`。节点 ID 为源 Transform PathID，`game_object` 为 GameObject PathID，两者均为字符串。子节点和组件槽使用原始顺序。空间、局部变换及世界矩阵的约定与 `skeleton` 相同。
- 节点的 `game_object_fields` 保留 GameObject 原字段。`components[].slot` 从 0 开始，`reference` 保存原 PPtr 及其定位状态。组件字段内的 PPtr 与 `material` 使用同一格式。外部引用仍指向源对象，导出器只展开当前对象树内 GameObject 的本地组件。
- `status=decoded` 表示通过 TypeTree 或专用布局的字段读取校验。`status=partial` 保存已读字段、`unknown_ranges` 和完整原记录。`status=raw` 保留 `raw_base64` 及 `raw_bytes`。MonoBehaviour 能读头部时另外保留 `m_Name`、`m_Enabled`、`m_GameObject` 和 `m_Script`。
- `status=unavailable` 表示组件槽只保留引用。四种状态计入导出清单 `components`。`decoder` 记录已读组件使用的布局，`script` 保存已定位的程序集、命名空间和类名。
- 已识别的角色模型组件在 `fields.model_prefab_paths` 中保留源路径及字段偏移。其他字段仍用 `unknown_ranges` 标记，并附完整原始记录。

## 地图分块、控制器与行为树

- `ea.scene.v1` 的 `parts` 以源分块和子关卡根为单位，各链接到 `ea.prefab.v1`。`associations` 记录同包、玩法 POI、同名 HLOD 或手工指定等关联。每个根保留自己的 Unity 坐标。`resources` 连接 `ea.scene_resource.v1`，记录引用者和读取状态。`gameplay` 保存相关玩法节点和空间数据。未解析的引用记在 `unresolved_references`。
- `ea.animator.v1` 的 `fields` 保留 AnimatorController、AnimatorOverrideController 或 AvatarMask 的原序列化字段。AnimatorController 另有 `view`，索引层、参数、状态机、各类过渡和混合节点。名称来自唯一的 `m_TOS` 匹配。状态及混合节点索引为本数组的零基序号。无法映射的目标保留原索引。
- `ea.behaviour.v1` 保留 NodeCanvas 图、Owner 或 Blackboard 的序列化字段。行为树的 `fields.connections` 保存图内节点数组的零基起终索引，源 JSON 中的 `$id`、`$ref` 和 Unity 引用表也保留。作用域和脚本行为由原始数据与执行环境决定。

## Unity Editor 导入

- `game_catalog/unity/` 的 `ea.unity_import.v1` 清单按控制器或导演实例保存。它保留原控制器字段或完整的演出结构，以及预览骨架、AvatarMask 和每项动作的转换结果。所有对象 ID 保留为字符串。带 SHA-256 的文件引用指向同目录下的 `ea.unity_clip.v1`。
- `ea.unity_clip.v1` 使用 Unity 局部坐标与 xyzw 四元数。Transform 根据完整相对路径 CRC32 绑定到所选骨架。时间表从零起算，同一姿势的多组曲线可复用一张时间表。ACL 和常量读取已有解码器，连续流式曲线按原多项式采样，阶梯曲线保留阶梯键。部分路径无法定位时清单保存剩余可用曲线及缺失哈希。
- 导入器在新目录生成 Unity 资产。Animator 使用编译状态的路径恢复嵌套层级，并用路径 CRC32 查找编译的 Entry／Exit 选择器。Timeline 使用原轨道层级、片段顺序和时间，为已核对的静态 Animator 引用或兼容预制体关系生成预览绑定。单独记录在导演绑定中的非预载预制体，须经过无冲突、无运行时挂点及轨道与子轨道完整 Transform 路径匹配，才生成预览绑定。未绑定片段保留时间和源身份。原始游戏行为、非 Transform 曲线及事件可在原导出数据中查回。

## Shader 与音频

- `ea.shader.v1` 的 `fields` 保存 Shader、ComputeShader 或 ShaderVariantCollection 的序列化字段。Vulkan 图形 Shader 另有 `vulkan` 记录 Pass 使用的程序版本、关键字、段号、偏移和各阶段 SPIR-V 文件。计算内核的阶段文件记在对应变体的 `spv` 字段。带转义的字符串可保留 UnityPy 从无效 UTF-8 源字节读出的代理码位。
- `vulkan.passes` 按 SubShader 和 Pass 的原序列列出标签、程序栏和变体索引。索引指向同一 JSON 中的 `vulkan.variants`，该行记录全局及局部关键字和阶段文件。`material --shader-profile` 连同原 PPtr 写 `shader_selection`，以所选画质包内的 CAB 与 PathID 精确定位。非共用角色 Shader 保留普通指针解析结果。缺少所选包或对象时清单记录具体原因。
- `ea.audio.v1` 的 `banks`、`events` 与 `media` 按源库、事件及记录键引用。`media.storage` 为 `embedded`、`prefetch` 或 `stream`。嵌入和预取记录的偏移在 APK 内未压缩的 BNK 数据中。预取引用可通过 `full_stream` 指向完整媒体。`external_voice` 以原表 ID 为键，记录语音名、语种媒体与相关事件候选。`play_events_without_media` 保留有 Play 动作而未定位到媒体的事件。解码后的 `wav` 保存文件名、采样率、声道数、位深、帧数和 SHA-256。
