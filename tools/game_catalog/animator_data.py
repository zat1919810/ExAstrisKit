"""Index the state machines, conditions and motion references in a player controller."""

from collections import defaultdict


def animator_view(fields):
    names = defaultdict(set)
    for key, name in fields["m_TOS"]:
        names[key].add(name)

    def name_of(key):
        return next(iter(names[key])) if len(names[key]) == 1 else None

    def conditions(records):
        return [dict(item["data"], parameter=name_of(item["data"]["m_EventID"])) for item in records]

    def destination(index, states, selectors):
        if index == 0xffffffff:
            return dict(kind="none")
        if index >= 30000:
            selector_index = index % 30000
            if selector_index < len(selectors):
                target = selectors[selector_index]
                name = name_of(target["m_FullPathID"])
                return dict(kind="entry" if target["m_IsEntry"] else "exit", selector=selector_index, name=name)
        elif 0 <= index < len(states):
            return dict(kind="state", state=index, name=name_of(states[index]["m_FullPathID"]))
        return dict(kind="unresolved", index=index)

    def transition(data, states, selectors, selector=False):
        key = "m_Destination" if selector else "m_DestinationState"
        result = dict(destination=destination(data[key], states, selectors),
                      conditions=conditions(data["m_ConditionConstantArray"]))
        if not selector:
            result["name"] = name_of(data["m_FullPathID"])
        return result

    controller = fields["m_Controller"]
    layers = [dict(index=i, name=name_of(layer["m_Binding"]), state_machine=layer["m_StateMachineIndex"],
                   body_mask=layer["m_BodyMask"], skeleton_mask=layer["m_SkeletonMask"]["data"]["m_Data"])
              for i, item in enumerate(controller["m_LayerArray"]) for layer in (item["data"],)]
    parameters = [dict(data, name=name_of(data["m_ID"]))
                  for data in controller["m_Values"]["data"]["m_ValueArray"]]
    clips = fields["m_AnimationClips"]
    machines = []
    for entry in controller["m_StateMachineArray"]:
        data = entry["data"]
        states = [item["data"] for item in data["m_StateConstantArray"]]
        selectors = [item["data"] for item in data["m_SelectorStateConstantArray"]]
        states_view = []
        for i, state in enumerate(states):
            trees = []
            for blend in state["m_BlendTreeConstantArray"]:
                motions = []
                for j, item in enumerate(blend["data"]["m_NodeArray"]):
                    motion = item["data"]
                    clip = motion["m_ClipID"]
                    motions.append(dict(index=j, children=motion["m_ChildIndices"],
                                        clip_index=None if clip == 0xffffffff else clip,
                                        clip=clips[clip] if 0 <= clip < len(clips) else None,
                                        parameter_x=name_of(motion["m_BlendEventID"]),
                                        parameter_y=name_of(motion["m_BlendEventYID"])))
                trees.append(motions)
            transitions = [transition(x["data"], states, selectors) for x in state["m_TransitionConstantArray"]]
            states_view.append(dict(index=i, name=name_of(state["m_NameID"]), path=name_of(state["m_FullPathID"]),
                                    blend_trees=trees, transitions=transitions))
        machines.append(dict(
            default_state=data["m_DefaultState"], states=states_view,
            any_state_transitions=[transition(x["data"], states, selectors)
                                   for x in data["m_AnyStateTransitionConstantArray"]],
            selectors=[dict(index=i, path=name_of(x["m_FullPathID"]), entry=x["m_IsEntry"],
                            transitions=[transition(t["data"], states, selectors, selector=True)
                                         for t in x["m_TransitionConstantArray"]])
                       for i, x in enumerate(selectors)],
        ))
    return dict(layers=layers, parameters=parameters, state_machines=machines)
