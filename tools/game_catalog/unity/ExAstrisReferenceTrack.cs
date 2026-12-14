using UnityEngine.Timeline;

namespace ExAstrisKit
{
    [TrackClipType(typeof(ExAstrisReferenceClip))]
    public sealed class ExAstrisReferenceTrack : TrackAsset
    {
        public string sourceTrack;
    }
}
