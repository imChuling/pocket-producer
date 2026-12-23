// Share only the latest positive hint from the existing /ready poll. A
// backgrounded tab or a missed poll must never permanently block a request.
let loadingUntil = 0;

export function noteAudioWarmup(loading: boolean) {
  loadingUntil = loading ? Date.now() + 12_000 : 0;
}

export function audioWarming() {
  return Date.now() < loadingUntil;
}
