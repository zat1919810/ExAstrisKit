using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UnityEditor;
using UnityEngine;

namespace ExAstrisKit
{
    public sealed partial class ExAstrisImporter
    {
        readonly string input;
        readonly string output;
        readonly JObject data;
        readonly List<string> warnings = new List<string>();
        readonly Dictionary<string, AnimationClip> clips = new Dictionary<string, AnimationClip>();

        ExAstrisImporter(string input, string output, JObject data)
        {
            this.input = input;
            this.output = output;
            this.data = data;
        }

        [MenuItem("Tools/ExAstris Kit/Import Animator or Timeline")]
        static void ImportMenu()
        {
            var file = EditorUtility.OpenFilePanel("Select unity_*.json", "", "json");
            if (file.Length != 0)
                Selection.activeObject = Import(file);
        }

        public static UnityEngine.Object Import(string file)
        {
            var json = File.ReadAllText(file);
            var data = JObject.Parse(json);
            string kind = Text(data["kind"]);
            if (Text(data["schema"]) != "ea.unity_import.v1" || (kind != "animator" && kind != "timeline"))
                throw new InvalidDataException("Choose an ExAstris Kit unity_*.json manifest.");

            const string root = "Assets/ExAstrisImported";
            if (!AssetDatabase.IsValidFolder(root))
                AssetDatabase.CreateFolder("Assets", "ExAstrisImported");
            var name = AssetName(Text(data["name"]));
            var path = AssetDatabase.GenerateUniqueAssetPath(root + "/" + name);
            string folder = AssetDatabase.GUIDToAssetPath(AssetDatabase.CreateFolder(root, Path.GetFileName(path)));
            if (String.IsNullOrEmpty(folder))
                throw new IOException("Could not create the import folder.");

            var importer = new ExAstrisImporter(Path.GetDirectoryName(Path.GetFullPath(file)), folder, data);
            try
            {
                var asset = kind == "animator" ? importer.ImportAnimator(name) : importer.ImportTimeline(name);
                File.Copy(file, folder + "/Source.json");
                File.WriteAllText(folder + "/ImportReport.json", new JObject
                {
                    ["kind"] = kind,
                    ["asset"] = AssetDatabase.GetAssetPath(asset),
                    ["animation_clips"] = importer.clips.Count,
                    ["warnings"] = new JArray(importer.warnings),
                }.ToString(Formatting.Indented));
                AssetDatabase.SaveAssets();
                AssetDatabase.Refresh();
                Debug.Log($"ExAstris Kit: {folder}, {importer.clips.Count} animation clips, {importer.warnings.Count} editor warnings");
                return asset;
            }
            catch
            {
                AssetDatabase.DeleteAsset(folder);
                throw;
            }
        }

        static string AssetName(string value)
        {
            const string bad = "<>:\"/\\|?*";
            value = String.Concat(value.Select(c => bad.Contains(c) || Char.IsControl(c) ? '_' : c)).Trim(' ', '.');
            return String.IsNullOrEmpty(value) ? "ExAstris" : value;
        }

        static bool Present(JToken value) => value != null && value.Type != JTokenType.Null;
        static string Text(JToken value) => Present(value) ? value.Value<string>() : "";
        static int Int(JToken value) => value.Value<int>();
        static uint UInt(JToken value) => value.Value<uint>();
        static bool Flag(JToken value) => value.Value<bool>();
        static float Float(JToken value)
        {
            if (value.Type == JTokenType.String)
            {
                switch (Text(value))
                {
                    case "+inf": return Single.PositiveInfinity;
                    case "-inf": return Single.NegativeInfinity;
                }
            }
            return value.Value<float>();
        }

        static double Seconds(JToken value) => value.Value<double>();
        static Vector2 Vec2(JToken value) => value is JObject
            ? new Vector2(Float(value["x"]), Float(value["y"])) : new Vector2(Float(value[0]), Float(value[1]));
        static Vector3 Vec3(JToken value) => new Vector3(Float(value[0]), Float(value[1]), Float(value[2]));
        static Quaternion Rotation(JToken value) =>
            new Quaternion(Float(value[0]), Float(value[1]), Float(value[2]), Float(value[3]));

        GameObject BuildRig(string rig, Transform parent)
        {
            var nodes = new Dictionary<string, Transform>();
            GameObject root = null;
            foreach (var row in data["rigs"][rig]["nodes"])
            {
                var obj = new GameObject(Text(row["name"]));
                nodes.Add(Text(row["id"]), obj.transform);
                var local = row["local"];
                obj.transform.SetParent(Present(row["parent"]) ? nodes[Text(row["parent"])] : parent, false);
                obj.transform.localPosition = Vec3(local["position"]);
                obj.transform.localRotation = Rotation(local["rotation"]);
                obj.transform.localScale = Vec3(local["scale"]);
                obj.SetActive(Flag(row["active"]));
                if (root == null)
                    root = obj;
            }
            return root;
        }

        AnimationClip ReadClip(JToken entry)
        {
            if (!Present(entry))
                return null;
            string file = Text(entry["file"]);
            if (Path.GetFileName(file) != file || Path.GetExtension(file) != ".json")
                throw new InvalidDataException($"Invalid clip file name: {file}");
            if (clips.TryGetValue(file, out var cached))
                return cached;
            byte[] bytes = File.ReadAllBytes(Path.Combine(input, file));
            using (var sha = SHA256.Create())
            {
                string hex = BitConverter.ToString(sha.ComputeHash(bytes)).Replace("-", "");
                if (!String.Equals(hex, Text(entry["sha256"]), StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException($"Clip hash mismatch: {file}");
            }
            var source = JObject.Parse(System.Text.Encoding.UTF8.GetString(bytes));
            if (Text(source["schema"]) != "ea.unity_clip.v1")
                throw new InvalidDataException($"Unsupported clip schema: {file}");
            var clip = new AnimationClip
            {
                name = Text(source["name"]),
                frameRate = Float(source["sample_rate"]) > 0 ? Float(source["sample_rate"]) : 60f,
            };
            var curveBindings = new List<EditorCurveBinding>();
            var curves = new List<AnimationCurve>();
            var times = source["time_tables"].Select(a => a.Select(Float).ToArray()).ToArray();
            foreach (var track in source["curves"])
            {
                string path = Text(track["path"]);
                string property;
                switch (Text(track["kind"]))
                {
                    case "translation": property = "m_LocalPosition."; break;
                    case "rotation": property = "m_LocalRotation."; break;
                    case "scale": property = "m_LocalScale."; break;
                    default: throw new InvalidDataException("Unknown animation channel.");
                }
                int dimensions = property == "m_LocalRotation." ? 4 : 3;
                var seconds = times[Int(track["times"])];
                var rows = track["values"];
                for (int axis = 0; axis < dimensions; axis++)
                {
                    var values = rows.Select(row => Float(row[axis])).ToArray();
                    curveBindings.Add(EditorCurveBinding.FloatCurve(path, typeof(Transform), property + "xyzw"[axis]));
                    curves.Add(SampledCurve(seconds, values, Flag(track["step"])));
                }
            }
            AnimationUtility.SetEditorCurves(clip, curveBindings.ToArray(), curves.ToArray());
            clip.EnsureQuaternionContinuity();
            var settings = AnimationUtility.GetAnimationClipSettings(clip);
            settings.loopTime = Flag(source["loop"]);
            AnimationUtility.SetAnimationClipSettings(clip, settings);
            const string motionFolder = "Motion";
            if (!AssetDatabase.IsValidFolder(output + "/" + motionFolder))
                AssetDatabase.CreateFolder(output, motionFolder);
            string pathToClip = output + "/" + motionFolder + "/" + AssetName(clip.name) + ".anim";
            AssetDatabase.CreateAsset(clip, AssetDatabase.GenerateUniqueAssetPath(pathToClip));
            clips.Add(file, clip);
            return clip;
        }

        static AnimationCurve SampledCurve(float[] times, float[] values, bool step)
        {
            if (values.Length != times.Length || values.Length == 0)
                throw new InvalidDataException("Invalid animation sample count.");
            var keys = new Keyframe[times.Length];
            float previous = 0f;
            for (int i = 0; i < keys.Length; i++)
            {
                float next = i + 1 == keys.Length ? 0f : (values[i + 1] - values[i]) / (times[i + 1] - times[i]);
                keys[i] = step ? new Keyframe(times[i], values[i], Single.PositiveInfinity, Single.PositiveInfinity)
                    : new Keyframe(times[i], values[i], previous, next);
                previous = next;
            }
            return new AnimationCurve(keys);
        }
    }
}
