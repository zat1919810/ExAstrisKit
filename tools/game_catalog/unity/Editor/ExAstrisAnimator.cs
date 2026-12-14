using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEditor;
using UnityEditor.Animations;
using UnityEngine;

namespace ExAstrisKit
{
    public sealed partial class ExAstrisImporter
    {
        sealed class StateMachine
        {
            public readonly Dictionary<string, AnimatorStateMachine> Groups = new Dictionary<string, AnimatorStateMachine>();
            public readonly Dictionary<uint, AnimatorStateMachine> Selectors = new Dictionary<uint, AnimatorStateMachine>();
            public AnimatorStateMachine Root;
            public AnimatorState[] States;
            public AnimatorStateMachine[] Owners;
            public JToken Source;
        }

        UnityEngine.Object ImportAnimator(string name)
        {
            string path = output + "/" + name + ".controller";
            var controller = AnimatorController.CreateAnimatorControllerAtPath(path);
            var fields = data["fields"];
            var records = fields["m_Controller"];
            var names = fields["m_TOS"].GroupBy(pair => UInt(pair[0])).ToDictionary(
                group => group.Key, group => group.Select(pair => Text(pair[1])).Distinct().ToArray());
            string Find(uint key) => names.TryGetValue(key, out var lookup) && lookup.Length == 1 ? lookup[0] : "";
            var parameters = new Dictionary<uint, string>();
            var defaults = records["m_DefaultValues"]["data"];
            foreach (var p in records["m_Values"]["data"]["m_ValueArray"])
            {
                uint hash = UInt(p["m_ID"]);
                string label = Find(hash);
                if (label.Length == 0)
                    label = "Parameter_" + hash;
                int index = Int(p["m_Index"]);
                var kind = (AnimatorControllerParameterType)Int(p["m_Type"]);
                var parameter = new AnimatorControllerParameter { name = label, type = kind };
                switch (kind)
                {
                    case AnimatorControllerParameterType.Float: parameter.defaultFloat = Float(defaults["m_FloatValues"][index]); break;
                    case AnimatorControllerParameterType.Int: parameter.defaultInt = Int(defaults["m_IntValues"][index]); break;
                    case AnimatorControllerParameterType.Bool: parameter.defaultBool = Flag(defaults["m_BoolValues"][index]); break;
                    case AnimatorControllerParameterType.Trigger: break;
                    default: throw new InvalidDataException($"Unsupported Animator parameter type {p["m_Type"]}");
                }
                controller.AddParameter(parameter);
                parameters.Add(hash, label);
            }
            int behaviours = fields["m_StateMachineBehaviours"].Count();
            if (behaviours > 0)
                warnings.Add($"{behaviours} game StateMachineBehaviour references are in Source.json.");

            var layerRows = records["m_LayerArray"].Select(x => x["data"]).ToArray();
            var machines = new Dictionary<int, StateMachine>();
            var baseLayers = new Dictionary<int, int>();
            var layers = new List<AnimatorControllerLayer>();
            for (int i = 0; i < layerRows.Length; i++)
            {
                var layer = layerRows[i];
                int mi = Int(layer["m_StateMachineIndex"]);
                int sync = Int(layer["m_StateMachineSynchronizedLayerIndex"]);
                string label = Find(UInt(layer["m_Binding"]));
                if (label.Length == 0)
                    label = "Layer " + i;
                AnimatorControllerLayer built;
                if (sync == 0)
                {
                    // AddLayer creates a persistent state-machine subasset.
                    if (i > 0)
                        controller.AddLayer(label);
                    built = controller.layers.Last();
                    built.stateMachine.name = label;
                    var machine = BuildStateMachine(built.stateMachine, records["m_StateMachineArray"][mi]["data"],
                                                    Find, parameters, controller);
                    machines.Add(mi, machine);
                    baseLayers.Add(mi, i);
                }
                else
                {
                    built = new AnimatorControllerLayer { syncedLayerIndex = baseLayers[mi] };
                }
                built.name = label;
                built.defaultWeight = Float(layer["m_DefaultWeight"]);
                built.iKPass = Flag(layer["m_IKPass"]);
                built.syncedLayerAffectsTiming = Flag(layer["m_SyncedLayerAffectsTiming"]);
                built.blendingMode = (AnimatorLayerBlendingMode)Int(layer["(int&)m_LayerBlendingMode"]);
                var mask = layer["m_BodyMask"];
                if (UInt(mask["word0"]) != UInt32.MaxValue || UInt(mask["word1"]) != UInt32.MaxValue ||
                    UInt(mask["word2"]) != 524287 || layer["m_SkeletonMask"]["data"]["m_Data"].Any())
                    warnings.Add($"Layer {label}: compiled mask retained in Source.json.");
                layers.Add(built);
                controller.layers = layers.ToArray();
            }
            for (int i = 0; i < layerRows.Length; i++)
            {
                int slot = Int(layerRows[i]["m_StateMachineSynchronizedLayerIndex"]);
                if (slot == 0)
                    continue;
                var machine = machines[Int(layerRows[i]["m_StateMachineIndex"])];
                var rows = machine.Source["m_StateConstantArray"].Select(x => x["data"]).ToArray();
                for (int j = 0; j < rows.Length; j++)
                    controller.SetStateEffectiveMotion(machine.States[j], ReadStateMotion(rows[j], slot, Find, controller), i);
            }
            EditorUtility.SetDirty(controller);

            GameObject rig = BuildRig(Text(data["root_rig"]), null);
            try
            {
                var animator = rig.AddComponent<Animator>();
                animator.runtimeAnimatorController = controller;
                PrefabUtility.SaveAsPrefabAsset(rig, output + "/" + name + "_Rig.prefab");
            }
            finally
            {
                UnityEngine.Object.DestroyImmediate(rig);
            }
            return controller;
        }

        StateMachine BuildStateMachine(AnimatorStateMachine root, JToken source, Func<uint, string> find,
                                       Dictionary<uint, string> parameters, AnimatorController controller)
        {
            var machine = new StateMachine { Root = root, Source = source };
            machine.Groups.Add(root.name, root);
            var rows = source["m_StateConstantArray"].Select(x => x["data"]).ToArray();
            machine.States = new AnimatorState[rows.Length];
            machine.Owners = new AnimatorStateMachine[rows.Length];
            for (int i = 0; i < rows.Length; i++)
            {
                var row = rows[i];
                string state = find(UInt(row["m_NameID"]));
                string full = find(UInt(row["m_FullPathID"]));
                string suffix = "." + state;
                var owner = root;
                if (state.Length > 0 && full.StartsWith(root.name + ".", StringComparison.Ordinal) &&
                    full.EndsWith(suffix, StringComparison.Ordinal))
                    owner = EnsureGroup(machine, full.Substring(0, full.Length - suffix.Length));
                else
                    warnings.Add($"Layer {root.name}: missing state path for index {i}.");
                var target = owner.AddState(state.Length == 0 ? "State " + i : state,
                                            Layout(owner.states.Length, 260));
                machine.States[i] = target;
                machine.Owners[i] = owner;
                target.motion = ReadStateMotion(row, 0, find, controller);
                target.tag = find(UInt(row["m_TagID"]));
                target.speed = Float(row["m_Speed"]);
                target.cycleOffset = Float(row["m_CycleOffset"]);
                target.mirror = Flag(row["m_Mirror"]);
                target.iKOnFeet = Flag(row["m_IKOnFeet"]);
                target.writeDefaultValues = Flag(row["m_WriteDefaultValues"]);
                target.speedParameterActive = parameters.TryGetValue(UInt(row["m_SpeedParamID"]), out string speed);
                target.mirrorParameterActive = parameters.TryGetValue(UInt(row["m_MirrorParamID"]), out string mirror);
                target.cycleOffsetParameterActive = parameters.TryGetValue(UInt(row["m_CycleOffsetParamID"]), out string cycle);
                target.timeParameterActive = parameters.TryGetValue(UInt(row["m_TimeParamID"]), out string time);
                target.speedParameter = speed ?? "";
                target.mirrorParameter = mirror ?? "";
                target.cycleOffsetParameter = cycle ?? "";
                target.timeParameter = time ?? "";
            }
            foreach (var pair in machine.Groups)
                machine.Selectors.Add(unchecked((uint)Animator.StringToHash(pair.Key)), pair.Value);

            uint defaultIndex = UInt(source["m_DefaultState"]);
            if (defaultIndex < machine.States.Length && machine.Owners[defaultIndex] == root)
                root.defaultState = machine.States[defaultIndex];
            for (int i = 0; i < rows.Length; i++)
                foreach (var trans in rows[i]["m_TransitionConstantArray"].Select(x => x["data"]))
                    AddStateTransition(machine, machine.States[i], machine.Owners[i], trans, parameters);
            foreach (var trans in source["m_AnyStateTransitionConstantArray"].Select(x => x["data"]))
                AddStateTransition(machine, null, root, trans, parameters);
            AddSelectorTransitions(machine, parameters);
            return machine;
        }

        static Vector3 Layout(int index, int offset) => new Vector3(offset + (index % 3) * 235, 90 * (index / 3 + 1), 0);

        static AnimatorStateMachine EnsureGroup(StateMachine machine, string path)
        {
            if (machine.Groups.TryGetValue(path, out var value))
                return value;
            int split = path.LastIndexOf('.');
            var parent = EnsureGroup(machine, path.Substring(0, split));
            var group = parent.AddStateMachine(path.Substring(split + 1), Layout(parent.stateMachines.Length, 45));
            machine.Groups.Add(path, group);
            return group;
        }

        Motion ReadStateMotion(JToken state, int slot, Func<uint, string> find, AnimatorController controller)
        {
            var indices = state["m_BlendTreeConstantIndexArray"];
            int tree = slot < indices.Count() ? Int(indices[slot]) : -1;
            if (tree < 0)
                return null;
            var nodes = state["m_BlendTreeConstantArray"][tree]["data"]["m_NodeArray"].Select(x => x["data"]).ToArray();
            if (nodes.Length == 0)
                return null;
            return ReadMotion(nodes, 0, new HashSet<int>(), find(UInt(state["m_NameID"])), find, controller);
        }

        Motion ReadMotion(JToken[] nodes, int index, HashSet<int> active, string state, Func<uint, string> parameter,
                          AnimatorController controller)
        {
            var node = nodes[index];
            var children = node["m_ChildIndices"].Select(Int).ToArray();
            if (children.Length == 0)
            {
                uint clip = UInt(node["m_ClipID"]);
                return clip < data["clips"].Count() ? ReadClip(data["clips"][(int)clip]) : null;
            }
            if (!active.Add(index))
                throw new InvalidDataException("Cyclic Animator blend tree.");
            var tree = new BlendTree
            {
                name = state.Length > 0 ? state + " Blend" : "Blend Tree",
                blendType = (BlendTreeType)Int(node["m_BlendType"]),
                blendParameter = parameter(UInt(node["m_BlendEventID"])),
                blendParameterY = parameter(UInt(node["m_BlendEventYID"])),
                useAutomaticThresholds = false
            };
            AssetDatabase.AddObjectToAsset(tree, controller);
            var one = node["m_Blend1dData"]["data"]["m_ChildThresholdArray"];
            var two = node["m_Blend2dData"]["data"]["m_ChildPositionArray"];
            var direct = node["m_BlendDirectData"]["data"];
            var directParams = direct["m_ChildBlendEventIDArray"];
            tree.children = children.Select((child, i) =>
            {
                var childData = nodes[child];
                Motion motion = ReadMotion(nodes, child, active, state, parameter, controller);
                float duration = Float(childData["m_Duration"]);
                float speed = motion is AnimationClip clip && duration > 0 && clip.length > 0 ? clip.length / duration : 1f;
                return new ChildMotion
                {
                    motion = motion, timeScale = speed,
                    cycleOffset = Float(childData["m_CycleOffset"]), mirror = Flag(childData["m_Mirror"]),
                    threshold = i < one.Count() ? Float(one[i]) : 0f,
                    position = i < two.Count() ? Vec2(two[i]) : Vector2.zero,
                    directBlendParameter = i < directParams.Count() ? parameter(UInt(directParams[i])) : "",
                };
            }).ToArray();
            if (tree.blendType == BlendTreeType.Direct)
            {
                var serialized = new SerializedObject(tree);
                var property = serialized.FindProperty("m_NormalizedBlendValues");
                if (property != null)
                {
                    property.boolValue = Flag(direct["m_NormalizedBlendValues"]);
                    serialized.ApplyModifiedPropertiesWithoutUndo();
                }
                else
                    warnings.Add($"State {state}: direct blend normalization retained in Source.json.");
            }
            active.Remove(index);
            return tree;
        }

        static (AnimatorState state, AnimatorStateMachine entry, AnimatorStateMachine exit)
            Destination(StateMachine machine, uint index)
        {
            if (index < machine.States.Length)
                return (machine.States[index], null, null);
            var selectors = machine.Source["m_SelectorStateConstantArray"];
            if (index < 30000 || index - 30000 >= selectors.Count())
                return (null, null, null);
            var source = selectors[(int)index - 30000]["data"];
            machine.Selectors.TryGetValue(UInt(source["m_FullPathID"]), out var target);
            return Flag(source["m_IsEntry"]) ? (null, target, null) : (null, null, target);
        }

        void AddStateTransition(StateMachine machine, AnimatorState source, AnimatorStateMachine owner,
                                JToken row, Dictionary<uint, string> parameters)
        {
            uint index = UInt(row["m_DestinationState"]);
            var (state, entry, exit) = Destination(machine, index);
            AnimatorStateTransition transition;
            if (source == null)
                transition = state != null ? owner.AddAnyStateTransition(state) :
                    entry != null ? owner.AddAnyStateTransition(entry) : null;
            else
                transition = state != null ? source.AddTransition(state) :
                    entry != null ? source.AddTransition(entry) : exit == owner ? source.AddExitTransition() : null;
            if (transition == null)
            {
                warnings.Add($"{owner.name}/{source?.name ?? "Any State"}: unresolved destination {index}.");
                return;
            }
            transition.duration = Float(row["m_TransitionDuration"]);
            transition.offset = Float(row["m_TransitionOffset"]);
            transition.exitTime = Float(row["m_ExitTime"]);
            transition.hasExitTime = Flag(row["m_HasExitTime"]);
            transition.hasFixedDuration = Flag(row["m_HasFixedDuration"]);
            transition.interruptionSource = (TransitionInterruptionSource)Int(row["m_InterruptionSource"]);
            transition.orderedInterruption = Flag(row["m_OrderedInterruption"]);
            transition.canTransitionToSelf = Flag(row["m_CanTransitionToSelf"]);
            AddConditions(transition, row, parameters);
        }

        void AddSelectorTransitions(StateMachine machine, Dictionary<uint, string> parameters)
        {
            var parents = machine.Groups.Values.SelectMany(g => g.stateMachines.Select(c => (c.stateMachine, g)))
                .ToDictionary(pair => pair.stateMachine, pair => pair.g);
            foreach (var source in machine.Source["m_SelectorStateConstantArray"].Select(x => x["data"]))
            {
                uint hash = UInt(source["m_FullPathID"]);
                if (!machine.Selectors.TryGetValue(hash, out var group))
                {
                    warnings.Add($"Layer {machine.Root.name}: unknown state-machine selector {hash}.");
                    continue;
                }
                bool isEntry = Flag(source["m_IsEntry"]);
                if (!isEntry && group == machine.Root)
                    continue;
                var rows = source["m_TransitionConstantArray"].Select(x => x["data"]).ToArray();
                for (int i = 0; i < rows.Length; i++)
                {
                    var row = rows[i];
                    uint index = UInt(row["m_Destination"]);
                    var (state, entry, exit) = Destination(machine, index);
                    AnimatorTransition transition = null;
                    if (isEntry)
                    {
                        if (i == rows.Length - 1 && !row["m_ConditionConstantArray"].Any() &&
                            state != null && machine.Owners[index] == group)
                        {
                            group.defaultState = state;
                            continue;
                        }
                        if (state != null)
                            transition = group.AddEntryTransition(state);
                        else if (entry != null && entry != group)
                            transition = group.AddEntryTransition(entry);
                    }
                    else
                    {
                        var parent = parents[group];
                        if (state != null)
                            transition = parent.AddStateMachineTransition(group, state);
                        else if (entry != null)
                            transition = parent.AddStateMachineTransition(group, entry);
                        else if (exit == parent)
                            transition = parent.AddStateMachineExitTransition(group);
                    }
                    if (transition == null)
                        warnings.Add($"{group.name}: unresolved {(isEntry ? "entry" : "exit")} destination {index}.");
                    else
                        AddConditions(transition, row, parameters);
                }
            }
        }

        void AddConditions(AnimatorTransitionBase transition, JToken row, Dictionary<uint, string> parameters)
        {
            foreach (var c in row["m_ConditionConstantArray"].Select(x => x["data"]))
            {
                uint hash = UInt(c["m_EventID"]);
                if (parameters.TryGetValue(hash, out string name))
                    transition.AddCondition((AnimatorConditionMode)Int(c["m_ConditionMode"]), Float(c["m_EventThreshold"]), name);
                else
                {
                    transition.mute = true;
                    warnings.Add($"Muted a transition with unrecognized condition parameter {hash}.");
                }
            }
        }
    }
}
