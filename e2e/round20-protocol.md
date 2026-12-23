# Round 20 – harmonic audition protocol

Keep R19 bounded automatic decisions intact. The R18 rejection gate cannot rescue rejected pairs. Provide a separate user-requested pitched search, including on small libraries. Do not turn its scores into automatic offers. No change to session insertion, grouping defaults or published numbers.

Learn from original vs adjacent accompaniment, time-displaced and transposed alternatives and progression disruptions, plus cross-recording contrasts. For the latter use a hidden teacher: an isolated MUSDB voice is the only query input, and its actual backing supplies a weak target for comparing foreign Freesound parts. No title, file ID, tempo annotation, supplied key or hidden backing at inference. Fit on MUSDB fit artists and Freesound train sources, choose regularization on dev. Freeze before evaluation. No human ratings.

1. Test on unseen MUSDB artists with held-out guitar and piano recordings. Evaluate ranking at zero edits separately from choosing an edit. Compare against static chroma and R19 time evidence at zero edits. For edited playback compare the hidden-reference agreement for the proposed shift and delay to unedited playback and a static shift search on the same pairs. Report counts grouped by song, including negative results. Similarity to the original accompaniment is a proxy and does not validate taste.
2. Test recovery of known shift and lag on held-out synchronized stems with controlled chroma and time perturbations. Count exact semitone, delay within one step and both. Separately use rendered external instrument recordings. These are transformation checks, not natural cross-song ground truth.
3. Replay identical automatic pools against R19 bounded. Exercise real browser playback, project persistence and undo offline. Use simulated preferences only. No deployment or cloud traffic.

## Follow-up after first frozen replay

The first head recovers both variables on only 6/50 real songs. Retain the first checkpoint and results. Learn a separate placement head from fit-only synthetic displacements of native backing, with a contrast over all 132 placements and fine onset correlation. Select by dev log loss. The cross-song head stays fixed. Replaying the original windows is diagnostic. Also report seconds 10–20 separately (the other half of each held-out window, same artists) and transfer to the short Freesound guitar and piano pool. No claim of a fresh set of artists.
