using UnityEngine;
using UnityEngine.Playables;
using UnityEngine.Timeline;

namespace ExAstrisKit
{
    public sealed class ExAstrisReferenceClip : PlayableAsset, ITimelineClipAsset
    {
        public string sourceClip;
        public string sourceType;
        public ClipCaps clipCaps => ClipCaps.All;

        public override Playable CreatePlayable(PlayableGraph graph, GameObject owner) => Playable.Create(graph);
    }
}
