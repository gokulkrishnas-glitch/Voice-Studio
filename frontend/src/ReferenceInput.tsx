import React, { useEffect, useRef, useState } from "react";
import { pcmFile } from "./voiceDesign";

export function ReferenceInput({
  file,
  pick,
}: {
  file: File | null;
  pick: (f: File | null) => void;
}) {
  const [phase, setPhase] = useState<
    "idle" | "starting" | "recording" | "processing"
  >("idle");
  const [error, setError] = useState("");
  const [url, setUrl] = useState("");
  const recorder = useRef<MediaRecorder>();
  const timer = useRef<number>();
  const mounted = useRef(true);
  const canRecord =
    typeof MediaRecorder !== "undefined" &&
    !!navigator.mediaDevices?.getUserMedia;
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      window.clearTimeout(timer.current);
      if (recorder.current?.state === "recording") recorder.current.stop();
      recorder.current?.stream.getTracks().forEach((t) => t.stop());
    };
  }, []);
  useEffect(() => {
    const clip = file ? URL.createObjectURL(file) : "";
    setUrl(clip);
    return () => {
      if (clip) URL.revokeObjectURL(clip);
    };
  }, [file]);
  async function record() {
    setPhase("starting");
    setError("");
    let stream: MediaStream | undefined;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1 },
      });
      if (!mounted.current) {
        stream.getTracks().forEach((t) => t.stop());
        return;
      }
      const capture = new MediaRecorder(stream);
      recorder.current = capture;
      const chunks: Blob[] = [];
      capture.ondataavailable = (event) => chunks.push(event.data);
      capture.onstop = async () => {
        window.clearTimeout(timer.current);
        capture.stream.getTracks().forEach((t) => t.stop());
        if (!mounted.current) return;
        setPhase("processing");
        try {
          const audio = await new OfflineAudioContext(
            1,
            1,
            24000,
          ).decodeAudioData(
            await new Blob(chunks, { type: capture.mimeType }).arrayBuffer(),
          );
          if (mounted.current)
            pick(
              pcmFile(
                audio.getChannelData(0).subarray(0, 720000),
                24000,
                "recorded-reference.wav",
              ),
            );
        } catch {
          if (mounted.current)
            setError(
              "Could not read the recording. Try again or choose an audio file.",
            );
        } finally {
          if (mounted.current) setPhase("idle");
        }
      };
      capture.start();
      setPhase("recording");
      timer.current = window.setTimeout(() => {
        if (capture.state === "recording") capture.stop();
      }, 30000);
    } catch {
      stream?.getTracks().forEach((t) => t.stop());
      if (mounted.current) {
        setError(
          "Microphone unavailable. Check browser permissions or choose a file.",
        );
        setPhase("idle");
      }
    }
  }
  return (
    <>
      <label>
        Reference recording
        <input
          required={!file}
          disabled={phase !== "idle"}
          type="file"
          accept=".mp3,.wav,audio/mpeg,audio/wav"
          onChange={(e) => pick(e.target.files?.[0] || null)}
        />
      </label>
      {canRecord && (
        <div className="buttons">
          <button
            type="button"
            disabled={phase === "starting" || phase === "processing"}
            onClick={() =>
              phase === "recording" ? recorder.current?.stop() : void record()
            }
          >
            {phase === "recording"
              ? "Stop recording"
              : phase === "starting"
                ? "Opening microphone…"
                : phase === "processing"
                  ? "Preparing recording…"
                  : "Record with microphone"}
          </button>
        </div>
      )}
      {url && (
        <audio aria-label="Your reference recording" controls src={url} />
      )}
      {error && (
        <p role="alert" className="warning">
          {error}
        </p>
      )}
    </>
  );
}
