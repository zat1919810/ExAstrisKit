using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using Newtonsoft.Json.Linq;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.Playables;
using UnityEngine.SceneManagement;
using UnityEngine.Timeline;

namespace ExAstrisKit
{
    public sealed partial class ExAstrisImporter
    {
        UnityEngine.Object ImportTimeline(string name)
        {
            var source = data["source"];
            var timeline = ScriptableObject.CreateInstance<TimelineAsset>();
            AssetDatabase.CreateAsset(timeline, output + "/" + name + ".playable");
            var settings = source["settings"];
            timeline.editorSettings.frameRate = Seconds(settings["fps"]);
            timeline.editorSettings.scenePreview = Flag(settings["scene_preview"]);
            timeline.durationMode = (TimelineAsset.DurationMode)Int(settings["duration_mode"]);
            if (timeline.durationMode == TimelineAsset.DurationMode.FixedLength)
                timeline.fixedDuration = Seconds(settings["fixed_duration"]);

            var tracks = new Dictionary<string, TrackAsset>();
            var rows = source["clips"].GroupBy(clip => Text(clip["track_id"])).ToDictionary(
                group => group.Key, group => group.OrderBy(clip => Int(clip["ordinal"])).ToArray());
            var masks = new Dictionary<string, AvatarMask>();
            foreach (var row in source["tracks"])
            {
                string id = Text(row["id"]);
                string label = Text(row["name"]);
                string kind = Text(row["type"]);
                var parent = Present(row["parent"]) ? tracks[Text(row["parent"])] : null;
                TrackAsset track;
                switch (kind)
                {
                    case "GroupTrack":
                        track = timeline.CreateTrack<GroupTrack>(parent, label);
                        break;
                    case "AnimationTrack":
                        var animation = timeline.CreateTrack<AnimationTrack>(parent, label);
                        ConfigureAnimationTrack(animation, row["animation"], data["track_import"][id], masks);
                        track = animation;
                        break;
                    case "ActivationTrack":
                        var activation = timeline.CreateTrack<ActivationTrack>(parent, label);
                        activation.postPlaybackState = (ActivationTrack.PostPlaybackState)Int(row["post_playback"]);
                        track = activation;
                        break;
                    case "MarkerTrack":
                        timeline.CreateMarkerTrack();
                        track = timeline.markerTrack;
                        break;
                    default:
                        var reference = timeline.CreateTrack<ExAstrisReferenceTrack>(parent, label);
                        reference.sourceTrack = id;
                        track = reference;
                        break;
                }
                track.name = label;
                track.muted = Flag(row["muted"]);
                track.locked = Flag(row["locked"]);
                tracks.Add(id, track);
                if (rows.TryGetValue(id, out var entries))
                    foreach (var clip in entries)
                        AddTimelineClip(track, clip);
                EditorUtility.SetDirty(track);
            }
            foreach (var marker in source["markers"])
            {
                if (!Present(marker["time"]))
                    continue;
                var owners = marker["sources"].Select(Text).Where(s => s.StartsWith("track:"))
                    .Select(s => tracks[s.Substring(6)]).Distinct().ToArray();
                if (owners.Length == 0)
                {
                    timeline.CreateMarkerTrack();
                    owners = new TrackAsset[] { timeline.markerTrack };
                }
                foreach (var owner in owners)
                {
                    var copy = owner.CreateMarker<ExAstrisReferenceMarker>(Seconds(marker["time"]));
                    copy.sourceMarker = Text(marker["id"]);
                    copy.sourceType = Text(marker["type"]);
                    copy.name = Text(marker["name"]);
                }
            }
            EditorUtility.SetDirty(timeline);
            SaveTimelinePreview(name, source, timeline, tracks);
            return timeline;
        }

        void ConfigureAnimationTrack(AnimationTrack track, JToken source, JToken options,
                                     Dictionary<string, AvatarMask> masks)
        {
            track.position = Vec3(source["position"]);
            track.eulerAngles = Vec3(source["euler"]);
            track.trackOffset = (TrackOffset)Int(source["track_offset"]);
            track.matchTargetFields = (MatchTargetFields)Int(source["match_fields"]);
            track.infiniteClipOffsetPosition = Vec3(source["infinite_position"]);
            track.infiniteClipOffsetEulerAngles = Vec3(source["infinite_euler"]);
            track.infiniteClipPreExtrapolation = (TimelineClip.ClipExtrapolation)Int(source["infinite_pre"]);
            track.infiniteClipPostExtrapolation = (TimelineClip.ClipExtrapolation)Int(source["infinite_post"]);
            if (Present(options["mask"]))
            {
                string key = Text(options["mask"]);
                if (!masks.TryGetValue(key, out var mask))
                {
                    var row = data["masks"][key];
                    mask = new AvatarMask { name = Text(row["m_Name"]) };
                    var body = row["m_Mask"];
                    for (int i = 0; i < Math.Min((int)AvatarMaskBodyPart.LastBodyPart, body.Count()); i++)
                        mask.SetHumanoidBodyPartActive((AvatarMaskBodyPart)i, Int(body[i]) != 0);
                    var elements = row["m_Elements"];
                    mask.transformCount = elements.Count();
                    for (int i = 0; i < elements.Count(); i++)
                    {
                        mask.SetTransformPath(i, Text(elements[i]["m_Path"]));
                        mask.SetTransformActive(i, Float(elements[i]["m_Weight"]) > 0);
                    }
                    AssetDatabase.CreateAsset(mask, AssetDatabase.GenerateUniqueAssetPath(
                        output + "/" + AssetName(mask.name) + ".mask"));
                    masks.Add(key, mask);
                }
                track.avatarMask = mask;
                track.applyAvatarMask = Flag(source["apply_mask"]);
            }
            var infinite = ReadClip(options["infinite_clip"]);
            if (infinite != null)
            {
                // Properties with internal setters are serialized by Timeline.
                var serialized = new SerializedObject(track);
                var field = serialized.FindProperty("m_InfiniteClip");
                if (field == null)
                    throw new InvalidOperationException("This Timeline package has an unknown infinite clip layout.");
                field.objectReferenceValue = infinite;
                serialized.FindProperty("m_InfiniteClipApplyFootIK").boolValue = Flag(source["foot_ik"]);
                serialized.FindProperty("m_InfiniteClipRemoveOffset").boolValue = Flag(source["remove_offset"]);
                serialized.FindProperty("m_InfiniteClipTimeOffset").doubleValue = Seconds(source["infinite_time_offset"]);
                serialized.FindProperty("mInfiniteClipLoop").intValue = Int(source["loop"]);
                serialized.ApplyModifiedPropertiesWithoutUndo();
            }
        }

        void AddTimelineClip(TrackAsset track, JToken source)
        {
            var kind = Text(source["type"]);
            TimelineClip clip;
            if (track is AnimationTrack && kind == "AnimationPlayableAsset")
            {
                clip = track.CreateClip<AnimationPlayableAsset>();
                var asset = (AnimationPlayableAsset)clip.asset;
                var parameters = source["data"];
                asset.clip = ReadClip(data["clips"][Text(source["uid"])]);
                asset.position = Vec3(parameters["position"]);
                asset.eulerAngles = Vec3(parameters["euler"]);
                asset.useTrackMatchFields = Flag(parameters["use_track_match"]);
                asset.matchTargetFields = (MatchTargetFields)Int(parameters["match_fields"]);
                asset.removeStartOffset = Flag(parameters["remove_start_offset"]);
                asset.applyFootIK = Flag(parameters["apply_foot_ik"]);
                asset.loop = (AnimationPlayableAsset.LoopMode)Int(parameters["loop"]);
            }
            else if (track is ActivationTrack && kind == "ActivationPlayableAsset")
            {
                clip = track.CreateDefaultClip();
            }
            else if (track is ExAstrisReferenceTrack)
            {
                clip = track.CreateClip<ExAstrisReferenceClip>();
                var reference = (ExAstrisReferenceClip)clip.asset;
                reference.sourceClip = Text(source["uid"]);
                reference.sourceType = kind;
            }
            else
            {
                warnings.Add($"{track.name}: clip {source["uid"]} ({kind}) retained in Source.json.");
                return;
            }

            clip.displayName = Text(source["display"]);
            clip.start = Seconds(source["start"]);
            clip.duration = Seconds(source["duration"]);
            clip.clipIn = Seconds(source["clip_in"]);
            if ((clip.clipCaps & ClipCaps.ClipIn) == 0 && Seconds(source["clip_in"]) > 0)
            {
                // Retain the source trim so it applies when an animation is assigned later.
                var trim = typeof(TimelineClip).GetField("m_ClipIn", BindingFlags.Instance | BindingFlags.NonPublic);
                if (trim != null)
                    trim.SetValue(clip, Seconds(source["clip_in"]));
                warnings.Add($"{track.name}: {clip.displayName} has a source trim pending an animation clip.");
            }
            clip.timeScale = Seconds(source["speed"]);
            clip.easeInDuration = Seconds(source["ease_in"]);
            clip.easeOutDuration = Seconds(source["ease_out"]);
            clip.blendInDuration = Seconds(source["blend_in"]);
            clip.blendOutDuration = Seconds(source["blend_out"]);
            clip.blendInCurveMode = (TimelineClip.BlendCurveMode)Int(source["blend_in_mode"]);
            clip.blendOutCurveMode = (TimelineClip.BlendCurveMode)Int(source["blend_out_mode"]);
            if (source["mix_in"]["keys"].Any())
                clip.mixInCurve = ReadMixCurve(source["mix_in"]["keys"]);
            if (source["mix_out"]["keys"].Any())
                clip.mixOutCurve = ReadMixCurve(source["mix_out"]["keys"]);
            if ((clip.clipCaps & ClipCaps.Extrapolation) != 0)
            {
                SetExtrapolation(clip, "Pre", source["pre_mode"], source["pre_time"]);
                SetExtrapolation(clip, "Post", source["post_mode"], source["post_time"]);
            }
        }

        static AnimationCurve ReadMixCurve(JToken rows) => new AnimationCurve(rows.Select(row =>
            new Keyframe(Float(row[0]), Float(row[1]), Float(row[2]), Float(row[3]), Float(row[5]), Float(row[6]))
            { weightedMode = (WeightedMode)Int(row[4]) }).ToArray());

        static void SetExtrapolation(TimelineClip clip, string prefix, JToken mode, JToken time)
        {
            const BindingFlags flags = BindingFlags.Instance | BindingFlags.NonPublic;
            var layout = typeof(TimelineClip);
            var modeField = layout.GetField($"m_{prefix}ExtrapolationMode", flags);
            var timeField = layout.GetField($"m_{prefix}ExtrapolationTime", flags);
            if (modeField == null || timeField == null)
                throw new InvalidOperationException("This Timeline package has an unknown clip extrapolation layout.");
            modeField.SetValue(clip, (TimelineClip.ClipExtrapolation)Int(mode));
            double seconds = time.Type == JTokenType.String ? Float(time) : Seconds(time);
            timeField.SetValue(clip, seconds);
        }

        void SaveTimelinePreview(string name, JToken source, TimelineAsset timeline, Dictionary<string, TrackAsset> tracks)
        {
            var scene = EditorSceneManager.NewPreviewScene();
            try
            {
                var root = new GameObject(name);
                SceneManager.MoveGameObjectToScene(root, scene);
                var director = root.AddComponent<PlayableDirector>();
                director.playableAsset = timeline;
                director.initialTime = Seconds(source["initial_time"]);
                director.playOnAwake = false;
                var instances = new Dictionary<string, Animator>();
                foreach (var row in source["tracks"])
                {
                    string id = Text(row["id"]);
                    if (!(tracks[id] is AnimationTrack track) || track.isSubTrack)
                        continue;
                    var options = data["track_import"][id];
                    if (!Present(options["rig"]))
                        continue;
                    string instance = Text(options["instance"]);
                    if (!instances.TryGetValue(instance, out var animator))
                    {
                        var holder = new GameObject(track.name);
                        holder.transform.SetParent(root.transform, false);
                        var placement = options["placement"];
                        if (Present(placement))
                        {
                            holder.transform.localPosition = Vec3(placement["position"]);
                            holder.transform.localEulerAngles = Vec3(placement["rotation"]);
                            holder.transform.localScale = Vec3(placement["scale"]);
                        }
                        var rig = BuildRig(Text(options["rig"]), holder.transform);
                        animator = rig.AddComponent<Animator>();
                        instances.Add(instance, animator);
                    }
                    director.SetGenericBinding(track, animator);
                }
                if (!PrefabUtility.SaveAsPrefabAsset(root, output + "/" + name + "_Preview.prefab"))
                    throw new IOException("Could not save the Timeline preview prefab.");
            }
            finally
            {
                EditorSceneManager.ClosePreviewScene(scene);
            }
        }
    }
}
