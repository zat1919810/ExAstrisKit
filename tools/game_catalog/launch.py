"""Interactive Windows front-end. All paths are passed as arguments, never as shell commands."""

from pathlib import Path
import hashlib
import sys
import unittest

HERE = Path(__file__).resolve().parent
HOME = HERE.parents[1]
sys.path.insert(0, str(HERE))
import catalog

SAMPLE = "C01/CS_C01_RS_08_DlgMeetMaster"
HIME = "Assets/Res/Prefabs/Characters/Hime/P_MS_Tpose_hero_01_scene.prefab"
WALK = "Assets/ArtRes/Characters/hero_01/Animation/scene/Ani_hero_01_walk.fbx"
RIBBON = "Assets/ArtRes/Characters/hero_01/Materials/M_hero_01_1_Ribbon.mat"
SILVER = ("assets/res/prefabs/effect/scene/cutsceneeffect/c03_effect/"
          "cs_c03_tw_01_sungoesout/p_scene_sungoesout03.prefab.ab")
PLAZA = "Assets/Res/Maps/C01/Chunks/C01_CentralMine_Plaza.prefab"
CONTROLLER = "Assets/ArtRes/Characters/hero_01/AC_Hero_01_Scene.controller"
AI = "assets/res/scriptableobjects/ai.ab"


def self_test():
    hashes = HOME / "SHA256SUMS.txt"
    if hashes.exists():
        files = hashes.read_text(encoding="utf-8").splitlines()
        for line in files:
            expected, path = line.split("  ", 1)
            dest = HOME / catalog.manifest.check_path(path)
            if (
                not dest.resolve().is_relative_to(HOME)
                or hashlib.sha256(dest.read_bytes()).hexdigest() != expected
            ):
                raise ValueError("文件校验失败：" + path)
        print(f"程序包校验通过：{len(files)} 个文件。")
    suite = unittest.defaultTestLoader.discover(str(HERE), pattern="test_*.py")
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    return 0 if result.wasSuccessful() else 1


def directory(prompt, default):
    text = input(f"{prompt}（直接回车 = {default}）：\n> ").strip().strip('"')
    return Path(text).expanduser().resolve() if text else default


def menu():
    print("来自星尘 · 解包工具 2.8 开发版  |  仅处理本地文件，输入 0 退出。")
    print("原始目录应同时包含 apk\\base.apk 和 data\\files\\Download。可拖入文件夹后回车。")
    source = directory("原始目录", HOME / "exastris_extract")
    work = directory("独立输出目录（建议短路径）", HOME / "work")

    def run(*arguments):
        catalog.main(["--root", str(source), "--work", str(work), *arguments])

    print("输出目录：", work)
    while True:
        print("""
 1 检查环境和目录                2 按关键词查演出
 3 解一段演出（含时间轴）        4 解薇的场景预制体和 PNG
 5 薇的口型映射                  6 自选资源路径和依赖
 7 全量解包、索引和剧情分析      8 核验已登记的全部解包结果
 9 离线自测                     10 导出网格（GLB / OBJ / FBX / glTF）
11 导出骨架和层级 JSON          12 导出蒙皮权重及 BindPose JSON
13 按关键词查资源路径           14 导出动画曲线 JSON
15 导出材质参数 JSON            16 导出原生 BlendShape JSON
17 导出预制体与组件 JSON        18 导出地图分块与关联资源
19 导出 Animator 控制器数据     20 导出 Shader 与 Vulkan 程序
21 导出 NodeCanvas 行为数据     22 索引 Wwise 音频或导出 WAV
23 组装角色 GLB（可附动画）     24 准备 Unity 控制器或时间轴
 0 退出""")
        option = input("> ").strip()
        try:
            if option == "0":
                return 0
            if option == "1":
                run("doctor")
            elif option in ("2", "13"):
                if not (work / "game_catalog/catalog.sqlite").is_file():
                    run("build")
                run(
                    "find",
                    input("关键词（回车列出全部）：").strip(),
                    "--in",
                    "scenes" if option == "2" else "assets",
                    "--limit",
                    "500",
                )
            elif option == "3":
                key = input("演出名称（回车使用 " + SAMPLE + "）：").strip() or SAMPLE
                images = ["--png"] if input("同时导出 PNG？[y/N] ").strip().lower() == "y" else []
                run("prepare", "--scene", key, *images)
            elif option == "4":
                run("prepare", HIME, "--png")
            elif option == "5":
                run("lips", "--name", "Hime")
            elif option == "6":
                if not (work / "game_catalog/catalog.sqlite").is_file():
                    run("build")
                key = input("先输入关键词搜索资源：").strip()
                if key:
                    run("find", key, "--limit", "40")
                path = input("完整资源路径或包名（回车取消）：").strip().strip('"')
                if path:
                    run("prepare", path)
            elif option == "7":
                if (
                    input(
                        "建议保留至少 10 GiB。会更新工具索引与报表，不改原包。输入 YES 确认："
                    ).strip()
                    != "YES"
                ):
                    continue
                run("build")
                run("unpack", "--all", "--verify")
                run("scan", "--all")
                run("build", "--skills", "--verify")
                run("report")
                run("timelines")
                run("components")
                run("story", "--all")
                run("lips")
            elif option == "8":
                run("unpack", "--cached", "--check")
            elif option in ("10", "11", "12", "16", "17"):
                cmd = {"10": "mesh", "11": "skeleton", "12": "skin", "16": "blendshape", "17": "prefab"}[option]
                example, label = (SILVER, "C03 特效包") if cmd == "blendshape" else (HIME, "薇场景预制体")
                print(f"用 13 可查询其他角色或资源。输入完整资源路径或包名，回车选{label}，0 取消：")
                path = input("> ").strip().strip('"') or example
                if path == "0":
                    continue
                extra = []
                if cmd == "mesh":
                    fmt = input("格式 glb / obj / fbx / gltf / all（回车 glb）：").strip().lower() or "glb"
                    extra.extend(["--format",fmt])
                if cmd not in ("skeleton", "prefab"):
                    name = input("按网格名筛选（回车保留目标内全部）：").strip()
                    if name:
                        extra.extend(["--name",name])
                if (source / "apk/base.apk").is_file():
                    extra.append("--prepare")
                run(cmd, path, *extra)
            elif option in ("14", "15"):
                cmd, example = ("animation", WALK) if option == "14" else ("material", RIBBON)
                print("用 13 查询路径。输入完整资源路径或包名，回车选样例，0 取消：")
                path = input("> ").strip().strip('"') or example
                if path == "0":
                    continue
                extra = []
                if cmd == "animation":
                    rig = input("可选骨架资源完整路径（回车保留路径哈希）：").strip().strip('"')
                    if rig:
                        extra.extend(["--rig", rig])
                if cmd == "material":
                    profile = input("同时提取原 Shader？输入 full 或 hq-taau-on 等画质档，直接回车只导出材质：\n> ").strip().lower()
                    if profile:
                        extra.extend(["--shader-profile", profile])
                if (source / "apk/base.apk").is_file():
                    extra.append("--prepare")
                run(cmd, path, *extra)
            elif option in ("18", "19", "20", "21"):
                cmd, example = {
                    "18": ("scene", PLAZA),
                    "19": ("animator", CONTROLLER),
                    "20": ("shader", ""),
                    "21": ("behaviour", AI),
                }[option]
                print(f"输入完整资源路径或包名，回车选择 {example or 'APK 内置 Shader'}，0 取消：")
                path = input("> ").strip().strip('"') or example
                if path == "0":
                    continue
                if cmd == "shader" and not path:
                    run("shader", "--builtin")
                else:
                    extra = ["--prepare"] if (source / "apk/base.apk").is_file() else []
                    run(cmd, path, *extra)
            elif option == "22":
                selection = input("1 按库，2 按事件，3 按媒体，4 全量。回车直接写全量索引，0 取消：\n> ").strip()
                if selection == "0":
                    continue
                if not selection:
                    run("audio", "--all", "--index-only")
                else:
                    flag = {"1": "--bank", "2": "--event", "3": "--media", "4": "--all"}.get(selection)
                    if flag is None:
                        raise ValueError("请选择 0 至 4")
                    args = [flag]
                    if flag != "--all":
                        target = input("输入确切名称、相对路径或 ID，回车取消：\n> ").strip().strip('"')
                        if not target:
                            continue
                        args.append(target)
                    if input("导出 WAV？需要 vgmstream 解码器。[y/N] ").strip().lower() == "y":
                        decoder = input("解码器 EXE 路径（回车使用 tools\\vgmstream\\dist）：\n> ").strip().strip('"')
                        if decoder:
                            args.extend(["--decoder", decoder])
                    else:
                        args.append("--index-only")
                    run("audio", *args)
            elif option == "23":
                path = input("用 13 查资源路径。输入完整角色预制体路径（回车选薇，0 取消）：\n> ").strip().strip('"')
                if path == "0":
                    continue
                extra = ["--prepare"] if (source / "apk/base.apk").is_file() else []
                clip = input("附加动画的完整资源路径或包名（可加 #PathID，回车只导模型）：\n> ").strip().strip('"')
                if clip:
                    extra.extend(["--animation", clip])
                run("model", path or HIME, *extra)
            elif option == "24":
                choice = input("1 Animator，2 Timeline，0 取消：\n> ").strip()
                extra = ["--prepare"] if (source / "apk/base.apk").is_file() else []
                if choice == "1":
                    path = input("控制器完整路径（回车选薇场景控制器）：\n> ").strip().strip('"') or CONTROLLER
                    rig = input("对应预制体完整路径（回车选薇场景预制体）：\n> ").strip().strip('"') or HIME
                    run("unity", "--controller", path, "--rig", rig, *extra)
                elif choice == "2":
                    scene = input(f"演出名称（回车使用 {SAMPLE}）：\n> ").strip() or SAMPLE
                    run("unity", "--scene", scene, *extra)
                else:
                    continue
                print("在 Unity 中用 Tools > ExAstris Kit 导入上方 unity_*.json。安装步骤见 README.md。")
            elif option == "9":
                if self_test() != 0:
                    raise ValueError("自测失败")
            else:
                continue
            print("本次操作结束。报表目录：", work / "game_catalog")
        except (Exception, SystemExit) as e:
            print("操作失败：", e, "\n请先执行 1；解包错误见 game_catalog/unpack_errors.csv。")


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["--self-test"]:
            sys.exit(self_test())
        if sys.argv[1:]:
            args = sys.argv[1:]
            if not any(x == "--work" or x.startswith("--work=") for x in args):
                args = ["--work", str(HOME / "work"), *args]
            catalog.main(args)
        else:
            sys.exit(menu())
    except (EOFError, KeyboardInterrupt):
        sys.exit(130)
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)
