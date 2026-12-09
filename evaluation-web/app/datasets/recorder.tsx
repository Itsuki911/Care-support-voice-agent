"use client";

import { useEffect, useRef, useState } from "react";
import { Mic, Square } from "lucide-react";
import { errorText } from "./studio-api";

export default function Recorder({
  upload,
  disabled,
}: {
  upload: (file: File) => Promise<void>;
  disabled: boolean;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const session = useRef<{ stop: (save: boolean) => void } | null>(null);
  const alive = useRef(true);
  const [status, setStatus] = useState<"idle" | "preparing" | "recording" | "saving">("idle");
  const [elapsed, setElapsed] = useState(0);
  const [error, setError] = useState("");

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      session.current?.stop(false);
    };
  }, []);

  async function start() {
    setError("");
    setStatus("preparing");
    let stream: MediaStream | undefined;
    let audio: AudioContext | undefined;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (!alive.current) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      const recorder = new MediaRecorder(stream);
      audio = new AudioContext();
      const analyser = audio.createAnalyser();
      audio.createMediaStreamSource(stream).connect(analyser);
      const samples = new Uint8Array(analyser.fftSize);
      const chunks: Blob[] = [];
      const started = performance.now();
      let frame = 0;
      let waveformColor: string | undefined;
      let save = true;
      const activeStream = stream;
      const activeAudio = audio;

      function close() {
        cancelAnimationFrame(frame);
        activeStream.getTracks().forEach((track) => track.stop());
        void activeAudio.close();
        session.current = null;
      }

      recorder.ondataavailable = (event) => {
        if (event.data.size) chunks.push(event.data);
      };
      recorder.onerror = () => {
        save = false;
        if (recorder.state !== "inactive") recorder.stop();
        if (alive.current) setError("Could not complete audio recording.");
      };
      recorder.onstop = async () => {
        close();
        if (!alive.current) return;
        if (save) {
          setStatus("saving");
          try {
            await upload(new File(chunks, "recording", { type: recorder.mimeType }));
          } catch (err) {
            if (alive.current) setError(errorText(err));
          }
        }
        if (alive.current) setStatus("idle");
      };
      session.current = {
        stop(store) {
          save = store;
          if (recorder.state !== "inactive") recorder.stop();
          cancelAnimationFrame(frame);
          activeStream.getTracks().forEach((track) => track.stop());
        },
      };

      function draw() {
        const duration = Math.floor((performance.now() - started) / 1000);
        setElapsed(duration);
        if (duration >= 59) {
          session.current?.stop(true);
          return;
        }
        const element = canvas.current;
        const context = element?.getContext("2d");
        if (element && context) {
          analyser.getByteTimeDomainData(samples);
          context.clearRect(0, 0, element.width, element.height);
          waveformColor ||= getComputedStyle(element).getPropertyValue("--accent").trim() || "#ea580c";
          context.strokeStyle = waveformColor;
          context.beginPath();
          for (let index = 0; index < samples.length; index++) {
            const x = (index / (samples.length - 1)) * element.width;
            const y = (samples[index] / 256) * element.height;
            if (index === 0) context.moveTo(x, y);
            else context.lineTo(x, y);
          }
          context.stroke();
        }
        frame = requestAnimationFrame(draw);
      }

      await audio.resume();
      if (!alive.current) {
        close();
        return;
      }
      recorder.start(200);
      setStatus("recording");
      setElapsed(0);
      frame = requestAnimationFrame(draw);
    } catch (err) {
      stream?.getTracks().forEach((track) => track.stop());
      if (audio?.state !== "closed") void audio?.close();
      session.current = null;
      if (alive.current) {
        setError(`Recording failed: ${errorText(err)}`);
        setStatus("idle");
      }
    }
  }

  return (
    <div className="studio-recorder">
      <div className="studio-actions" style={{ marginTop: 0 }}>
        {status === "recording" ? (
          <button type="button" className="studio-btn danger sm" onClick={() => session.current?.stop(true)}>
            <Square size={13} /> Stop Recording
          </button>
        ) : (
          <button
            type="button"
            className="studio-btn accent-outline sm"
            disabled={disabled || status !== "idle"}
            onClick={start}
          >
            <Mic size={13} />
            {status === "saving" ? "Converting..." : status === "preparing" ? "Preparing..." : "Record / Re-record"}
          </button>
        )}
        <span className="studio-recorder-time" aria-label="Recording duration">
          {elapsed}s
        </span>
        <label style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
          <span>Upload Audio</span>
          <input
            type="file"
            accept="audio/*,.webm,.mp4"
            disabled={disabled || status !== "idle"}
            onChange={async (e) => {
              const input = e.currentTarget;
              const file = input.files?.[0];
              input.value = "";
              if (!file) return;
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
      {status === "recording" && <canvas ref={canvas} width={480} height={44} aria-label="Recording waveform" />}
      {error && (
        <p role="alert" className="studio-error" style={{ marginTop: 8 }}>
          {error}
        </p>
      )}
    </div>
  );
}
