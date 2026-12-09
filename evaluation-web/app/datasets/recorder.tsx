"use client";

import { useEffect, useRef, useState } from "react";
import { Mic, Pause, Play, RotateCcw, Square } from "lucide-react";
import { errorText } from "./studio-api";

const BAR_COUNT = 48;

function formatTimer(ms: number): string {
  const safe = Math.max(0, ms);
  const totalSec = Math.floor(safe / 1000);
  const mins = Math.floor(totalSec / 60);
  const secs = totalSec % 60;
  const centis = Math.floor((safe % 1000) / 10);
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}.${String(centis).padStart(2, "0")}`;
}

function drawBars(canvas: HTMLCanvasElement | null, levels: number[], color: string) {
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  const { width, height } = canvas;
  ctx.clearRect(0, 0, width, height);
  const gap = 4;
  const barWidth = Math.max(2, (width - gap * (levels.length - 1)) / levels.length);
  const centerY = height / 2;
  ctx.fillStyle = color;

  for (let i = 0; i < levels.length; i++) {
    const amp = Math.max(0.06, Math.min(1, levels[i]));
    const barHeight = Math.max(3, amp * (height - 8));
    const x = i * (barWidth + gap);
    const y = centerY - barHeight / 2;
    ctx.fillRect(x, y, barWidth, barHeight);
  }
}

export default function Recorder({
  upload,
  audioSrc,
  disabled,
}: {
  upload: (file: File) => Promise<void>;
  audioSrc?: string;
  disabled: boolean;
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const audioElRef = useRef<HTMLAudioElement>(null);
  const sessionRef = useRef<{ stop: (save: boolean) => void } | null>(null);
  const aliveRef = useRef(true);
  const barsRef = useRef<number[]>(Array(BAR_COUNT).fill(0.08));

  const [status, setStatus] = useState<"idle" | "preparing" | "recording" | "saving">("idle");
  const [elapsedMs, setElapsedMs] = useState(0);
  const [localUrl, setLocalUrl] = useState<string | null>(null);
  const [playing, setPlaying] = useState(false);
  const [error, setError] = useState("");

  const playbackUrl = localUrl || audioSrc || undefined;

  useEffect(() => {
    aliveRef.current = true;
    const accent = canvasRef.current
      ? getComputedStyle(canvasRef.current).getPropertyValue("--accent").trim() || "#ea580c"
      : "#ea580c";
    drawBars(canvasRef.current, barsRef.current, accent);
    return () => {
      aliveRef.current = false;
      sessionRef.current?.stop(false);
    };
  }, []);

  useEffect(() => {
    return () => {
      if (localUrl) URL.revokeObjectURL(localUrl);
    };
  }, [localUrl]);

  async function startRecording() {
    if (disabled || status !== "idle") return;
    if (audioElRef.current) {
      audioElRef.current.pause();
      setPlaying(false);
    }
    setError("");
    setStatus("preparing");
    let stream: MediaStream | undefined;
    let audioCtx: AudioContext | undefined;

    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (!aliveRef.current) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }

      const recorder = new MediaRecorder(stream);
      audioCtx = new AudioContext();
      const analyser = audioCtx.createAnalyser();
      analyser.fftSize = 256;
      audioCtx.createMediaStreamSource(stream).connect(analyser);
      const samples = new Uint8Array(analyser.fftSize);
      const chunks: Blob[] = [];
      const started = performance.now();
      let frame = 0;
      let save = true;
      const activeStream = stream;
      const activeAudio = audioCtx;
      barsRef.current = Array(BAR_COUNT).fill(0.08);

      function cleanup() {
        cancelAnimationFrame(frame);
        activeStream.getTracks().forEach((track) => track.stop());
        void activeAudio.close();
        sessionRef.current = null;
      }

      recorder.ondataavailable = (event) => {
        if (event.data.size) chunks.push(event.data);
      };

      recorder.onerror = () => {
        save = false;
        if (recorder.state !== "inactive") recorder.stop();
        if (aliveRef.current) setError("Could not complete audio recording.");
      };

      recorder.onstop = async () => {
        cleanup();
        if (!aliveRef.current) return;
        if (save && chunks.length > 0) {
          const blob = new Blob(chunks, { type: recorder.mimeType || "audio/webm" });
          const preview = URL.createObjectURL(blob);
          setLocalUrl((prev) => {
            if (prev) URL.revokeObjectURL(prev);
            return preview;
          });
          setStatus("saving");
          try {
            await upload(new File([blob], "recording.webm", { type: blob.type }));
          } catch (err) {
            if (aliveRef.current) setError(errorText(err));
          }
        }
        if (aliveRef.current) setStatus("idle");
      };

      sessionRef.current = {
        stop(shouldSave) {
          save = shouldSave;
          if (recorder.state !== "inactive") recorder.stop();
          cancelAnimationFrame(frame);
          activeStream.getTracks().forEach((track) => track.stop());
        },
      };

      const accentColor = canvasRef.current
        ? getComputedStyle(canvasRef.current).getPropertyValue("--accent").trim() || "#ea580c"
        : "#ea580c";

      function tick() {
        const ms = performance.now() - started;
        setElapsedMs(ms);
        if (ms >= 59_000) {
          sessionRef.current?.stop(true);
          return;
        }
        analyser.getByteTimeDomainData(samples);
        let peak = 0;
        for (let i = 0; i < samples.length; i++) {
          const v = Math.abs(samples[i] - 128) / 128;
          if (v > peak) peak = v;
        }
        const nextBars = barsRef.current.slice(1);
        nextBars.push(Math.min(1, peak * 2.4));
        barsRef.current = nextBars;
        drawBars(canvasRef.current, nextBars, accentColor);
        frame = requestAnimationFrame(tick);
      }

      await audioCtx.resume();
      if (!aliveRef.current) {
        cleanup();
        return;
      }
      recorder.start(200);
      setStatus("recording");
      setElapsedMs(0);
      frame = requestAnimationFrame(tick);
    } catch (err) {
      stream?.getTracks().forEach((track) => track.stop());
      if (audioCtx?.state !== "closed") void audioCtx?.close();
      sessionRef.current = null;
      if (aliveRef.current) {
        setError(`Recording failed: ${errorText(err)}`);
        setStatus("idle");
      }
    }
  }

  function handleStop() {
    sessionRef.current?.stop(true);
  }

  function handleReset() {
    if (status === "recording") {
      sessionRef.current?.stop(false);
    }
    if (audioElRef.current) {
      audioElRef.current.pause();
      audioElRef.current.currentTime = 0;
    }
    setPlaying(false);
    setElapsedMs(0);
    setError("");
    barsRef.current = Array(BAR_COUNT).fill(0.08);
    const accent = canvasRef.current
      ? getComputedStyle(canvasRef.current).getPropertyValue("--accent").trim() || "#ea580c"
      : "#ea580c";
    drawBars(canvasRef.current, barsRef.current, accent);
  }

  function togglePlayback() {
    const el = audioElRef.current;
    if (!el || !playbackUrl) return;
    if (playing) {
      el.pause();
      setPlaying(false);
    } else {
      void el.play().then(
        () => setPlaying(true),
        (err) => setError(`Playback failed: ${errorText(err)}`),
      );
    }
  }

  return (
    <div className="studio-recorder">
      <div className="studio-recorder-head">
        <span className="studio-recorder-title">Record Sample</span>
        <span className="studio-badge">
          {status === "recording"
            ? "Recording"
            : status === "saving"
              ? "Converting to WAV..."
              : status === "preparing"
                ? "Preparing Mic..."
                : playbackUrl
                  ? "Audio Ready"
                  : "Ready"}
        </span>
      </div>

      <div className="studio-recorder-body">
        <div
          className={`studio-recorder-timer ${status === "recording" ? "recording" : ""}`}
          aria-label="Recording duration"
        >
          {formatTimer(elapsedMs)}
        </div>

        <canvas
          ref={canvasRef}
          width={520}
          height={64}
          className="studio-recorder-wave"
          aria-label="Recording waveform"
        />

        <div className="studio-recorder-controls" role="group" aria-label="Recording controls">
          <button
            type="button"
            className="studio-transport-btn"
            title="Reset / Re-record"
            aria-label="Reset / Re-record"
            disabled={disabled || status === "saving" || status === "preparing"}
            onClick={handleReset}
          >
            <RotateCcw size={16} />
          </button>

          <button
            type="button"
            className={`studio-transport-btn record-main ${status === "recording" ? "active" : ""}`}
            title={status === "recording" ? "Recording..." : "Start Recording"}
            aria-label="Start Recording"
            disabled={disabled || status !== "idle"}
            onClick={startRecording}
          >
            <Mic size={20} />
          </button>

          <button
            type="button"
            className="studio-transport-btn"
            title="Stop Recording"
            aria-label="Stop Recording"
            disabled={status !== "recording"}
            onClick={handleStop}
          >
            <Square size={15} />
          </button>

          <button
            type="button"
            className="studio-transport-btn"
            title={playing ? "Pause" : "Play Recorded Audio"}
            aria-label={playing ? "Pause" : "Play Recorded Audio"}
            disabled={!playbackUrl || status === "recording" || status === "saving"}
            onClick={togglePlayback}
          >
            {playing ? <Pause size={16} /> : <Play size={16} />}
          </button>
        </div>

        {playbackUrl && (
          <audio
            ref={audioElRef}
            src={playbackUrl}
            preload="metadata"
            onEnded={() => setPlaying(false)}
            onLoadedMetadata={(e) => {
              const dur = e.currentTarget.duration;
              if (Number.isFinite(dur) && dur > 0 && elapsedMs === 0) {
                setElapsedMs(dur * 1000);
              }
            }}
            style={{ width: "100%", maxWidth: 520 }}
            controls
          />
        )}

        <div className="studio-recorder-foot">
          <span>WAV / 16-bit PCM / Mono (auto-converted on upload)</span>
          <label className="studio-recorder-upload">
            <span>Or upload audio:</span>
            <input
              type="file"
              accept="audio/*,.webm,.mp4,.wav"
              disabled={disabled || status !== "idle"}
              onChange={async (e) => {
                const input = e.currentTarget;
                const file = input.files?.[0];
                input.value = "";
                if (!file) return;
                const preview = URL.createObjectURL(file);
                setLocalUrl((prev) => {
                  if (prev) URL.revokeObjectURL(prev);
                  return preview;
                });
                setStatus("saving");
                setError("");
                try {
                  await upload(file);
                } catch (err) {
                  setError(errorText(err));
                } finally {
                  setStatus("idle");
                }
              }}
            />
          </label>
        </div>
      </div>

      {error && (
        <div role="alert" className="studio-banner error" style={{ borderLeft: 0, borderRight: 0, borderBottom: 0 }}>
          {error}
        </div>
      )}
    </div>
  );
}
