"""Additional checks on librosa's measured grid, never on the session grid."""
import numpy as np


def varying_spacing(gaps):
    """Sustained drift in note spacing, distinct from alternating long/short swing."""
    if len(gaps) < 12:
        return False
    groups = np.array_split(gaps, 4)
    medians = np.array([np.median(group) for group in groups])
    scale = np.median(medians)
    if scale <= 0 or np.ptp(medians) < .25 * scale:
        return False
    # Local regularity plus a directional change, not merely sparse phrasing.
    changes = np.diff(medians)
    return (np.all(changes > 0) or np.all(changes < 0)) and all(
        np.median(np.abs(group - value)) <= max(.035, .12 * value)
        for group, value in zip(groups, medians)
    )


def changing_accents(envelope, fps):
    """A piano note can trigger several onsets. Compare the louder attacks too."""
    if envelope is None or not fps or len(envelope) < 5 * fps:
        return False
    from scipy.signal import find_peaks

    x = np.asarray(envelope)
    peaks, _ = find_peaks(x, height=.20 * x.max(), distance=max(1, round(.25 * fps)))
    gaps = np.diff(peaks) / fps
    if len(gaps) < 12 or not varying_spacing(gaps):
        return False
    # Reject isolated breaks and accidental note-density changes.
    return np.mean(np.abs(np.diff(gaps)) < .15 * np.median(gaps)) >= .75


def accented_subdivision(times, beats, energy, fps, tracker, rate):
    """Require repeated louder attacks at the tracked beats across the take."""
    if energy is None or not fps or not tracker or len(beats) < 6 or len(energy) == 0:
        return None
    factor = round(rate / tracker)
    if factor not in (2, 3, 4) or abs(rate / tracker - factor) > .05 * factor:
        return None
    points = np.rint(times * fps).astype(int)
    levels = np.asarray(energy)[np.clip(points[:, None] + [-1, 0, 1], 0, len(energy)-1)].max(axis=1)
    grid = np.asarray(beats)
    idx = np.searchsorted(grid, times)
    dist = np.minimum(abs(times - grid[np.maximum(idx-1, 0)]),
                      abs(times - grid[np.minimum(idx, len(grid)-1)]))
    strong = dist <= min(.075, .33 * 60 / rate)
    weak = levels[~strong]
    if len(weak) < 5 or strong.sum() < .75 * len(grid):
        return None
    baseline = np.median(weak)
    if baseline > 0 and np.mean(levels[strong] >= 1.6 * baseline) >= .75:
        return factor
    return None


def stable_subdivisions(envelope, fps, tempo):
    """Look for a repeating energy pattern when note detection misses attacks.

    Test the tracked tempo and its subdivisions within a small quantization
    tolerance. Require the same two harmonics in both halves and the full clip.
    """
    if envelope is None or not fps or not 60 <= tempo <= 150 or len(envelope) < 8 * fps:
        return False
    env = np.asarray(envelope, dtype=float)
    if not np.isfinite(env).all():
        return False
    # A slightly detuned grid must stay coherent across the full recording.
    size = 1 << max(13, (4 * len(env) - 1).bit_length())
    center = tempo * size / (60 * fps)
    bins = np.arange(max(1, round(.96 * center)), round(1.04 * center)+1)
    if 4 * bins[-1] > size//2:
        return False
    passing = np.ones((2, len(bins)), dtype=bool)
    for x in (env, *np.array_split(env, 2)):
        y = np.maximum(0, x - np.median(x))
        if y.sum() <= 1e-8 or y.max() > .25 * y.sum():
            return False
        power = np.abs(np.fft.rfft(y, n=size)) / y.sum()
        passing &= np.array([np.minimum(power[k*bins], power[2*k*bins]) >= .30 for k in (1, 2)])
        if not passing.any():
            return False
    return True

def _matches_subdivision(notes, period):
    """Test local spacing even when the tracker lost phase across a rest."""
    if len(notes) < 6:
        return False
    gaps = np.diff(notes)
    for factor in (1, 2, 3, 4):
        unit = period / factor
        regular = gaps[np.abs(gaps - unit) <= max(.045, .10 * unit)]
        if len(regular) >= .75 * len(gaps) and abs(regular.mean() - unit) <= .04 * unit:
            return True
    return False


def grid_warning(beats, times, near, period):
    """Check the supported span and local phase of a tracked beat sequence."""
    if len(beats) < 6:
        return None
    active = times[-1] - times[0]
    # Do not mistake a silent lead-in or a single isolated pickup for free time.
    if active >= 8 and beats[-1] - beats[0] < .60 * active:
        edges = (times[times < beats[0] - period], times[times > beats[-1] + period])
        outside = sum(len(x) for x in edges if not _matches_subdivision(x, period))
        if outside >= max(6, .25 * len(times)):
            return "partial_grid"
    if len(beats) < 10 or np.mean(near <= min(.09, .16 * period)) < .7:
        return None
    # Compare overlapping phrases rather than the first and last tempo.
    # A rubato phrase can return to the original rate. Ignore single-beat
    # jitter, pauses and alternating subdivisions on a steady pulse.
    for start in range(0, len(beats) - 9, 12):
        group = beats[start:start+24]
        steps = np.diff(group)
        if np.any(abs(steps - period) > .4 * period):
            continue
        local = (group[3:] - group[:-3]) / 3
        if np.ptp(local) < .20 * period:
            continue
        linear = np.linspace(group[0], group[-1], len(group))
        phase = np.convolve(group - linear, np.ones(3)/3, mode="valid")
        if np.ptp(phase) >= .32 * period:
            return "timing_varies"
    return None
