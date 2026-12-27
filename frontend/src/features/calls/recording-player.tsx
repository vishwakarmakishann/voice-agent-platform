"use client";

import { Download, Headphones } from "lucide-react";
import { type Ref, useEffect, useImperativeHandle, useRef, useState } from "react";

import { cx } from "@/components/ui";

const SPEEDS = [0.75, 1, 1.25, 1.5, 2];

/**
 * Web Audio's standard stereo-to-mono downmix is 0.5 × (L + R). Each voice is recorded on its own
 * channel, so a gain of exactly 2 restores every voice to its recorded level.
 */
const MONO_RESTORE_GAIN = 2;

type Graph = { context: AudioContext; mix: GainNode };

/** Lets a page play the recording from a moment, e.g. from a line of the transcript. */
export type PlayerControls = { playFrom: (ms: number) => void };

/** Brick-wall limiter: when both people speak at once the mono sum can exceed full scale. */
function createLimiter(context: AudioContext): DynamicsCompressorNode {
  return new DynamicsCompressorNode(context, {
    threshold: -1, // dBFS
    knee: 0,
    ratio: 20,
    attack: 0.003, // seconds
    release: 0.1,
  });
}

/**
 * Recordings are stereo: caller on the left channel, agent on the right. By default playback is
 * mixed so both voices come out of both speakers; "Separate channels" plays the original stereo
 * (useful for reviewing who spoke when). The downloaded file is always the original.
 */
export function RecordingPlayer({
  src,
  filename,
  ref,
  onTime,
}: {
  src: string;
  filename: string;
  ref?: Ref<PlayerControls>;
  /** Called as playback moves (in ms into the recording). */
  onTime?: (ms: number) => void;
}) {
  const audioRef = useRef<HTMLAudioElement>(null);
  useImperativeHandle(ref, () => ({
    playFrom(ms: number) {
      const audio = audioRef.current;
      if (!audio) return;
      audio.currentTime = ms / 1000;
      void audio.play(); // starts the Web Audio graph via onPlay, like the play button
    },
  }));
  const graphRef = useRef<Graph | null>(null);
  const [separate, setSeparate] = useState(false);
  const [speed, setSpeed] = useState(1);

  function applyMode(graph: Graph, separateChannels: boolean) {
    graph.mix.channelCount = separateChannels ? 2 : 1;
    graph.mix.channelCountMode = "explicit";
    graph.mix.channelInterpretation = "speakers";
    graph.mix.gain.value = separateChannels ? 1 : MONO_RESTORE_GAIN;
  }

  // The Web Audio graph can only be created after a user gesture, so build it on first play.
  function onPlay() {
    const audio = audioRef.current;
    if (!audio) return;
    if (!graphRef.current) {
      const context = new AudioContext();
      const mix = context.createGain();
      const limiter = createLimiter(context);
      context.createMediaElementSource(audio).connect(mix);
      mix.connect(limiter);
      limiter.connect(context.destination);
      graphRef.current = { context, mix };
      applyMode(graphRef.current, separate);
    }
    void graphRef.current.context.resume();
  }

  useEffect(() => {
    if (graphRef.current) applyMode(graphRef.current, separate);
  }, [separate]);

  useEffect(() => {
    if (audioRef.current) audioRef.current.playbackRate = speed;
  }, [speed]);

  useEffect(
    () => () => {
      void graphRef.current?.context.close();
    },
    [],
  );

  return (
    <div className="space-y-3">
      <audio
        ref={audioRef}
        controls
        preload="metadata"
        src={src}
        onPlay={onPlay}
        onTimeUpdate={(e) => onTime?.(e.currentTarget.currentTime * 1000)}
        className="w-full"
      >
        <track kind="captions" />
      </audio>
      <div className="flex flex-wrap items-center gap-3 text-sm text-ink-3">
        <label className="flex items-center gap-2">
          Speed
          <select
            value={speed}
            onChange={(e) => setSpeed(Number(e.target.value))}
            className="rounded-control border border-line-strong bg-surface px-2 py-1 text-ink"
          >
            {SPEEDS.map((s) => (
              <option key={s} value={s}>{s}×</option>
            ))}
          </select>
        </label>
        <button
          type="button"
          aria-pressed={separate}
          onClick={() => setSeparate((v) => !v)}
          title="Caller on the left speaker, agent on the right"
          className={cx(
            "flex items-center gap-1.5 rounded-control border px-2.5 py-1",
            separate ? "border-accent-line bg-accent-subtle text-accent" : "border-line-strong text-ink-2 hover:bg-hover",
          )}
        >
          <Headphones className="size-4" aria-hidden /> Separate channels
        </button>
        <a
          href={src}
          download={filename}
          className="ml-auto flex items-center gap-1.5 rounded-control border border-line-strong px-2.5 py-1 text-ink-2 hover:bg-hover"
        >
          <Download className="size-4" aria-hidden /> Download
        </a>
      </div>
    </div>
  );
}
