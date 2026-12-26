import type { Metadata } from "next";

import { Console } from "@/features/console/console";

export const metadata: Metadata = { title: "Voice Console" };

export default function ConsolePage() {
  return (
    <div className="h-full">
      <Console />
    </div>
  );
}
