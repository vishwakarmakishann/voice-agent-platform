import type { Metadata } from "next";

import { Console } from "@/features/console/console";

export const metadata: Metadata = { title: "Console" };

export default function ConsolePage() {
  return <Console />;
}
