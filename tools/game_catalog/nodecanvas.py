"""Read serialized NodeCanvas graphs and their Unity reference tables."""

import json


NODECANVAS = "ParadoxNotion.dll"
NODECANVAS_TYPES = {
    ("NodeCanvas.BehaviourTrees", "BehaviourTree"),
    ("NodeCanvas.BehaviourTrees", "BehaviourTreeOwner"),
    ("NodeCanvas.Framework", "Blackboard"),
}


def object_json(text):
    def pairs(values):
        result = dict(values)
        if len(values) != len(result):
            raise ValueError("duplicate key in NodeCanvas JSON")
        return result

    def invalid_number(name):
        raise ValueError(f"invalid number in NodeCanvas JSON: {name}")

    value = json.loads(text, object_pairs_hook=pairs, parse_constant=invalid_number)
    if not isinstance(value, dict):
        raise ValueError("NodeCanvas payload is not a JSON object")
    return value


def graph_fields(graph):
    nodes = graph["nodes"]
    if graph["type"] != "NodeCanvas.BehaviourTrees.BehaviourTree":
        raise ValueError("unexpected NodeCanvas graph type")
    ids = {}
    for index, node in enumerate(nodes):
        node_id = node.get("$id")
        if node_id is None:
            continue
        if node_id in ids:
            raise ValueError(f"duplicate NodeCanvas node ID: {node_id}")
        ids[node_id] = index
    connections = []
    for link in graph["connections"]:
        source = ids[link["_sourceNode"]["$ref"]]
        target = ids[link["_targetNode"]["$ref"]]
        connections.append(dict(source_node=source, target_node=target))
    return connections


def graph_source(r):
    return dict(_version=r.f(), _category=r.text(), _comments=r.text(),
                _translation=dict(zip(("x", "y"), r.get("2f"))),
                _zoomFactor=r.f(), _type=r.text())


def variable_list(r, ref):
    return [dict(data=object_json(r.text()), object_references=[ref(p) for p in r.refs()])
            for _ in range(r.count(8))]


def read_nodecanvas(kind, r, ref):
    if kind == "BehaviourTree":
        graph = object_json(r.text())
        data = dict(_serializedGraph=graph, _objectReferences=[ref(p) for p in r.refs()],
                    _graphSource=graph_source(r), connections=graph_fields(graph))
    elif kind == "BehaviourTreeOwner":
        exposed = variable_list(r, ref)
        text = r.text()
        bound_refs = [ref(p) for p in r.refs()]
        source = graph_source(r)
        activation, enable, disable = r.get("3i")
        lock_overrides, preinitialize, padding = r.get("BBH")
        if lock_overrides > 1 or preinitialize > 1 or padding:
            raise ValueError("invalid NodeCanvas owner flags")
        data = dict(_serializedExposedParameters=exposed,
                    _boundGraphSerialization=object_json(text) if text else None,
                    _boundGraphObjectReferences=bound_refs, _boundGraphSource=source,
                    _firstActivation=activation, _enableAction=enable, _disableAction=disable,
                    _lockBoundGraphPrefabOverrides=bool(lock_overrides), _preInitializeSubGraphs=bool(preinitialize),
                    _updateMode=r.i(), _graph=ref(r.ptr()), _blackboard=ref(r.ptr()))
    elif kind == "Blackboard":
        parent = ref(r.ptr())
        board = object_json(r.text())
        if not isinstance(board.get("_variables"), dict):
            raise ValueError("missing Blackboard variable dictionary")
        data = dict(_parentBlackboard=parent, _serializedBlackboard=board,
                    _objectReferences=[ref(p) for p in r.refs()], _serializedVariables=variable_list(r, ref))
    else:
        raise ValueError(f"unsupported NodeCanvas script: {kind}")
    r.end()
    return data
