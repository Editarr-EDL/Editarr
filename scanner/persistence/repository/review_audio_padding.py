"""Apply a review's audio padding to output ranges without editing base cues."""


def can_pad_audio_finding(scan, finding) -> bool:
    """Only pad audio intervals whose stored scan timing is known to be raw."""
    return bool(
        scan.audio_findings_unpadded
        and finding is not None
        and finding.source == "audio"
        and finding.end_seconds is not None
        and not finding.manually_added
        and not finding.manually_edited
    )


def padded_audio_interval(start, end, padding: float, *, duration_seconds=None):
    """Expand both sides by seconds, bounded by the physical media runtime."""
    if not padding or end is None:
        return start, end
    padded_end = end + padding
    if duration_seconds is not None:
        padded_end = min(duration_seconds, padded_end)
    return max(0.0, start - padding), padded_end
