# Cloud Run and Audiotool check, 2026-12-19 UTC

Production remained on `pocket-producer-00144-qbb`. At the end of round four
the `cold-check` tag pointed to `pocket-producer-00153-zax` with zero production
traffic. See [round five](round-five.md) for the subsequent revisions. The
Vercel site was unchanged. The first build used the full Dockerfile.
Subsequent builds reused a pinned candidate image and replaced the files
under test. The final build used 00150-tis as its base, skipping the
discarded 00151-vuv experiment.

## Startup and first save

Cloud Run reported the following intervals from each instance start.
The old release logged a text-only CLAP warmup. The candidates also ran
a synthetic tone through the codec and audio encoder before reporting ready.
Times for the HTTP uploads include the client's network round trip. Every
upload used four seconds of synthetic audio in a separate test library.

| Revision | Start reason | API listening | CLAP warmup | First WAV save | Second save |
| --- | --- | ---: | ---: | ---: | ---: |
| 00144-qbb | Autoscaling | 18.98 s | 109.93 s, text only | — | — |
| 00149-vod | Deployment | 5.94 s | 103 s | 41.82 s | 1.33 s WAV |
| 00150-tis | Deployment | 7.61 s | 102 s | 1.45 s | 2.45 s WebM |
| 00151-vuv | Deployment | 7.89 s | 94.71 s | 0.98 s | 23.94 s WebM during scale-out |
| 00153-zax | Deployment | 9.14 s | 89.03 s | 1.35 s | 2.15 s WebM |
| 00153-zax | Autoscaling after idle | 8.03 s | 97.47 s | — | — |

Save means HTTP 202 with a fragment identifier. Starting with 00150-tis,
the save path checks the decoded frame count and keeps librosa analysis
in the background. Storage initialization runs off the event loop. The
service still uses 2 vCPUs, 4 GiB of memory and a minimum of zero instances.

00151-vuv also read 3,556 Python and native dependency files in parallel.
The initial MongoDB ping took 12.89 s versus 5.18 s on 00150-tis. The
second WebM request coincided with the start of another instance. We
removed this extra prefetch. These are single observations with different
instance histories, so they cannot isolate the cause of the variation.

## First request after idle

These timings start at the client and include the network round trip.
For the production origin the first `GET /ready` returned 503 after
22.50 s. A subsequent request succeeded in 1.07 s. On the tagged 00150-tis
origin the same cold request returned 503 at 11.36 s. The probe first
observed a 200 at 16.64 s and audio readiness at 107.02 s.

00153-zax gives MongoDB up to five seconds to connect before starting
the optional clients and the audio model. During rollout the handshake
took 1.43 s. The API continues to report a failed database ping as 503.
The final request on this instance began at 11:34:37 UTC. Cloud Run
logged shutdown at 11:49:46 and a new AUTOSCALING instance at 11:51:26.
MongoDB connected in 1.45 s during startup. The first client request
returned HTTP 200 at 12.03 s with MongoDB reachable and CLAP loading.
The probe first observed CLAP ready and Fusion registered at 98.06 s.
Polling every five seconds limits the precision of this observation.
The idle check used only `/ready`. The uploads below ran on the earlier
rollout instance, after the API had started listening.

## Real API checks

Each candidate ran with a temporary, unprivileged Firebase user. Requests
used the normal authentication middleware, GCS, MongoDB, Vertex AI and
the packaged model weights. The test clock for 00153-zax started during
warmup and included sign-in. Both fragments had tags and 1,024-dimensional
vectors by 84.20 s. At 159.94 s both had project links and grouping had
finished. Cleanup found one project. The API observations below come from
that same run.

| Path | Observation |
| --- | --- |
| CLAP still loading | Explicit session encoding returned 503 in 0.69 s. Rules returned 200 in 0.35 s. |
| Gemini | Intent returned parsed fields in 3.44 s. Both audio calls produced structured tags. |
| Playback | A byte range returned 206 in 1.72 s and matched the submitted WAV. |
| Session | Two requests took 0.96 and 0.92 s. Both returned one complete vector and a beat grid. |
| Fusion | Three calls took 0.67, 0.54 and 0.55 s. Each served both candidates with no fallback. |
| Beat Fit | A separate request served beat-fit-v1 in 0.43 s. |
| Missing audio | Removing the session embeddings produced a flagged Rules fallback in 0.50 s. |

For each result, the client applied the sigmoid to the dot product of
the five stored weights and the first five returned signals. Each score
matched the API within 0.00001. The two logged measurements for beat
chroma and onsets did not enter the score.
The two-second timeout covers ranker execution. It does not bound downloading
samples, encoding, database operations or network time.

## Live DAW round trip

This portion used the local production build of the frontend, a loopback
test identity adapter, the 00149-vod candidate and real Audiotool OAuth,
Nexus, sample storage and project services. The adapter forwarded requests
under the temporary Firebase identity. The Audiotool credentials stayed in
the browser. The 00153-zax API run above did not repeat the upload.

1. Created the empty draft **Phantom Equator** and opened it through the
   public app and the local client. Both read 120 BPM and zero tracks.
2. Requested Rules, previewed **Steady Electronic Pulse**, inserted it and
   observed the first audio track and the project link.
3. Requested Fusion using the uploaded Nexus sample. The session endpoint
   took 6.90 s and ranking took 0.79 s. Repeating the suggestion sent only
   a ranking request, which took 0.75 s.
4. Undid the insertion, confirmed the unlink and the four feedback events,
   then confirmed the empty-session fallback. Reopening the document still
   showed zero tracks. The public client also showed zero tracks.

The four temporary identities, eight GCS objects and test records were
removed. The empty Audiotool draft and one synthetic sample remain. Undo
does not delete cloud samples. No musician preferences, production load
percentiles or audio quality judgments were measured.

## Local changes after the cloud runs

The Memory and Producer tools omit raw embeddings and representation
arrays from the model context. A MongoDB fixture verified that the
pair scorer still receives the audio vector and stored frames stay intact.
A local CPU test used two four-second synthetic tones, the real MS-CLAP
adapter, chroma and beat frames. A
single neighbour serialized to 30,469 bytes before filtering and 203
bytes afterward, with the same Fusion pair score, title, tags and note.
This is a payload measurement for that fixture. No cloud latency, token
savings or grouping quality were measured for this change.

The local frontend also handles projects that finish opening out of
order and cancels pending Nexus downloads when leaving the page. Capture
and session analysis share a limit of three concurrent downloads per
operation. Controller and component tests exercise these cases. The
browser runs in the [workflow guide](README.md) use a local Nexus
document and synthetic microphone.
