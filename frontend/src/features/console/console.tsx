"use client";

import { LiveKitRoom, RoomAudioRenderer } from "@livekit/components-react";
import { Phone } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { Button, Card, ErrorNotice, PageHeader } from "@/components/ui";
import { api, type Schemas, unwrap } from "@/lib/api/client";

import { LiveCall } from "./live-call";

type Session = Schemas["StartCallResponse"];
type Phase =
  | { kind: "idle" }
  | { kind: "starting" }
  | { kind: "live"; session: Session }
  | { kind: "ended"; callId: string };

export function Console() {
  const [phase, setPhase] = useState<Phase>({ kind: "idle" });
  const [error, setError] = useState<Error>();

  async function startCall() {
    setError(undefined);
    setPhase({ kind: "starting" });
    try {
      const session = unwrap(await api.POST("/api/calls"));
      setPhase({ kind: "live", session });
    } catch (err) {
      setError(err instanceof Error ? err : new Error("Could not start the call"));
      setPhase({ kind: "idle" });
    }
  }

  return (
    <div className="mx-auto max-w-4xl">
      <PageHeader
        title="Console"
        description="Talk to the agent from your browser. Every call is recorded and shows up in Calls."
      />
      {error && (
        <div className="mb-4">
          <ErrorNotice error={error} />
        </div>
      )}

      {phase.kind === "live" ? (
        <LiveKitRoom
          serverUrl={phase.session.livekit_url}
          token={phase.session.token}
          connect
          audio
          video={false}
          onDisconnected={() => setPhase({ kind: "ended", callId: phase.session.call_id })}
          onError={(err) => setError(err)}
        >
          <RoomAudioRenderer />
          <LiveCall />
        </LiveKitRoom>
      ) : (
        <Card className="flex flex-col items-center gap-4 px-6 py-14 text-center">
          {phase.kind === "ended" ? (
            <>
              <p className="text-sm text-slate-600">The call has ended.</p>
              <div className="flex gap-2">
                <Link
                  href={`/calls/${phase.callId}`}
                  className="rounded-md px-3.5 py-2 text-sm font-medium text-brand-700 ring-1 ring-brand-100 hover:bg-brand-50"
                >
                  View call details
                </Link>
                <Button onClick={startCall}>
                  <Phone className="size-4" aria-hidden /> New call
                </Button>
              </div>
            </>
          ) : (
            <>
              <p className="max-w-md text-sm text-slate-600">
                Your browser will ask for microphone access. You can also type messages during the
                call.
              </p>
              <Button onClick={startCall} disabled={phase.kind === "starting"}>
                <Phone className="size-4" aria-hidden />
                {phase.kind === "starting" ? "Starting…" : "Start a call"}
              </Button>
            </>
          )}
        </Card>
      )}
    </div>
  );
}
