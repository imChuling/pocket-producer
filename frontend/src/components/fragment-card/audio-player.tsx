"use client";

import { useState, useRef, useCallback, useEffect } from "react";
import { Loader2, Play, Pause, Pencil } from "lucide-react";
import { getIdToken } from "@/lib/firebase";

interface AudioPlayerProps {
  fragmentId: string;
  displayTitle: string;
  fragmentKey?: string | null;
  bpm?: number | null;
  hasAudio: boolean;
  editing: boolean;
  editTitle: string;
  onEditTitleChange: (v: string) => void;
  onStartEditing: () => void;
  onSaveTitle: () => void;
  onCancelEditing: () => void;
  inputRef: React.RefObject<HTMLInputElement | null>;
}

export function AudioPlayer({
  fragmentId,
  displayTitle,
  fragmentKey,
  bpm,
  hasAudio,
  editing,
  editTitle,
  onEditTitleChange,
  onStartEditing,
  onSaveTitle,
  onCancelEditing,
  inputRef,
}: AudioPlayerProps) {
  const [playError, setPlayError] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [loadingAudio, setLoadingAudio] = useState(false);
  const [progress, setProgress] = useState(0);
  const [duration, setDuration] = useState(0);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const objectUrlRef = useRef<string | null>(null);
  const audition = useRef<AbortController | null>(null);
  const playingRef = useRef(false);

  useEffect(() => {
    return () => {
      audition.current?.abort();
      const audio = audioRef.current;
      if (audio) {
        audio.pause();
        audio.ontimeupdate = null;
        audio.ondurationchange = null;
        audio.onloadedmetadata = null;
        audio.onended = null;
        audio.onerror = null;
        audioRef.current = null;
      }
      if (objectUrlRef.current) {
        URL.revokeObjectURL(objectUrlRef.current);
        objectUrlRef.current = null;
      }
    };
  }, []);

  function formatTime(sec: number): string {
    if (!Number.isFinite(sec) || sec < 0) return "0:00";
    const m = Math.floor(sec / 60);
    const s = Math.floor(sec % 60);
    return `${m}:${s.toString().padStart(2, "0")}`;
  }

  const togglePlay = useCallback(async () => {
    setPlayError(false);
    if (playingRef.current) {
      window.dispatchEvent(new Event("pp:stop-auditions"));
      return;
    }
    // Only the active card listens. A later play or record click also
    // cancels downloads that haven't reached audio.play() yet.
    window.dispatchEvent(new Event("pp:stop-auditions"));
    const controller = new AbortController();
    audition.current = controller;
    const { signal } = controller;
    window.addEventListener("pp:stop-auditions", () => {
      controller.abort();
      audioRef.current?.pause();
      playingRef.current = false;
      setPlaying(false);
      setLoadingAudio(false);
    }, { once: true, signal });

    setLoadingAudio(true);
    try {
      if (audioRef.current) {
        await audioRef.current.play();
        if (signal.aborted) return;
        playingRef.current = true;
        setPlaying(true);
        return;
      }
      const res = await fetch(`/api/fragments/${fragmentId}/audio`, {
        signal,
        headers: { Authorization: `Bearer ${await getIdToken()}` },
      });
      if (!res.ok) throw new Error("Failed to load audio");
      const blob = await res.blob();
      // The card may have gone while the audio loaded; a clip that starts
      // now would play with no UI to stop it and hold its blob until unload.
      if (signal.aborted) return;
      const url = URL.createObjectURL(blob);
      objectUrlRef.current = url;

      const audio = new Audio(url);
      let realDuration = 0;

      const onTimeUpdate = () => {
        const d = audio.duration;
        if (Number.isFinite(d) && d > 0 && realDuration === 0) {
          realDuration = d;
          setDuration(d);
        }
        if (realDuration > 0) {
          setProgress(audio.currentTime / realDuration);
        }
      };

      audio.ontimeupdate = onTimeUpdate;
      audio.ondurationchange = () => {
        const d = audio.duration;
        if (Number.isFinite(d) && d > 0) {
          realDuration = d;
          setDuration(d);
        }
      };

      audio.onloadedmetadata = () => {
        if (!Number.isFinite(audio.duration)) {
          const prevTime = audio.currentTime;
          audio.currentTime = 1e10;
          audio.addEventListener("seeked", function onSeeked() {
            audio.removeEventListener("seeked", onSeeked);
            const d = audio.duration;
            if (Number.isFinite(d) && d > 0) {
              realDuration = d;
              setDuration(d);
            }
            audio.currentTime = prevTime;
          });
        } else {
          realDuration = audio.duration;
          setDuration(audio.duration);
        }
      };

      audio.onended = () => {
        playingRef.current = false;
        setPlaying(false);
        setProgress(0);
      };
      audio.onerror = () => {
        setPlayError(true);
        playingRef.current = false;
        setPlaying(false);
        if (objectUrlRef.current) {
          URL.revokeObjectURL(objectUrlRef.current);
          objectUrlRef.current = null;
        }
        audioRef.current = null;
      };
      audioRef.current = audio;
      await audio.play();
      if (signal.aborted) return;
      playingRef.current = true;
      setPlaying(true);
    } catch {
      if (!signal.aborted) setPlayError(true);
    } finally {
      if (!signal.aborted) setLoadingAudio(false);
    }
  }, [fragmentId]);

  return (
    <div className="space-y-2.5">
      {playError && <p role="alert" className="text-xs text-amber-700">Playback failed. Try again.</p>}
      <div className="flex items-center gap-3">
        <button
          onClick={togglePlay}
          disabled={!hasAudio || loadingAudio}
          className="flex-shrink-0 w-11 h-11 rounded-full flex items-center justify-center hover:scale-105 transition-all duration-200 cursor-pointer disabled:opacity-30 btn-press"
          style={{
            background: playing
              ? "linear-gradient(135deg, #1a1a2e, #2a2a44)"
              : "linear-gradient(135deg, #1a1a2a, #222236)",
            boxShadow: playing
              ? "0 0 20px rgba(160,181,235,0.25), 0 2px 8px rgba(0,0,0,0.15)"
              : "0 2px 8px rgba(160,181,235,0.08), 0 2px 6px rgba(0,0,0,0.08)",
          }}
          aria-label={playing ? "Pause" : "Play"}
        >
          {loadingAudio ? (
            <Loader2 size={14} className="text-white animate-spin" />
          ) : playing ? (
            <Pause size={14} className="text-white" />
          ) : (
            <Play size={14} className="text-white ml-0.5" />
          )}
        </button>
        <div className="flex flex-col gap-0.5 min-w-0 flex-1">
          {editing ? (
            <div className="flex items-center gap-1.5">
              <input
                ref={inputRef}
                value={editTitle}
                onChange={(e) => onEditTitleChange(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") onSaveTitle();
                  if (e.key === "Escape") onCancelEditing();
                }}
                onBlur={onSaveTitle}
                className="text-sm text-obsidian bg-powder rounded-lg px-2.5 py-1 outline-none border border-chalk focus:border-gravel w-full transition-colors"
                autoFocus
              />
            </div>
          ) : (
            <div className="flex items-center gap-1.5 group/title">
              <span className="text-sm text-obsidian font-medium truncate">
                {displayTitle}
              </span>
              <button
                onClick={onStartEditing}
                className="p-0.5 rounded opacity-0 group-hover/title:opacity-100 focus-visible:opacity-100 pointer-coarse:opacity-100 hover:bg-powder transition-all cursor-pointer"
                aria-label="Edit title"
              >
                <Pencil size={11} className="text-slate" />
              </button>
            </div>
          )}
          {(fragmentKey || bpm) && (
            <span className="font-mono text-xs text-gravel">
              {fragmentKey ?? ""}
              {fragmentKey && bpm ? " · " : ""}
              {bpm ? `${bpm} BPM` : ""}
            </span>
          )}
        </div>
      </div>
      {(playing || progress > 0 || duration > 0) && (
        <div className="flex items-center gap-2">
          <span className="font-mono text-[10px] text-slate w-8 text-right flex-shrink-0">
            {formatTime((progress * duration) || 0)}
          </span>
          <input
            type="range"
            min={0}
            max={duration || 1}
            step={0.01}
            disabled={!duration}
            value={progress * duration}
            aria-label={`Seek ${displayTitle}`}
            aria-valuetext={`${formatTime(progress * duration)} of ${formatTime(duration)}`}
            className="h-9 min-w-0 flex-1 cursor-pointer accent-[#4a8c62]"
            onChange={event => {
              const audio = audioRef.current;
              if (!audio || !duration) return;
              const time = event.currentTarget.valueAsNumber;
              audio.currentTime = time;
              setProgress(time / duration);
            }}
          />
          <span className="font-mono text-[10px] text-slate w-8 flex-shrink-0">
            {formatTime(duration || 0)}
          </span>
        </div>
      )}
    </div>
  );
}
