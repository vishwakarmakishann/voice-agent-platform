import type { Metadata } from "next";

import { Logo } from "@/components/logo";
import { PRODUCT_NAME } from "@/lib/brand";

import { LoginForm } from "./login-form";

export const metadata: Metadata = { title: "Sign in" };

export default async function LoginPage(props: PageProps<"/login">) {
  const { next } = await props.searchParams;
  const target =
    typeof next === "string" && next.startsWith("/") && !next.startsWith("//") ? next : "/console";
  return (
    <div className="flex min-h-dvh items-center justify-center px-4">
      <div className="w-full max-w-sm">
        <div className="mb-6 flex flex-col items-center gap-3 text-center">
          <Logo markOnly size={44} />
          <div>
            <h1 className="text-[22px] font-semibold tracking-tight">{PRODUCT_NAME}</h1>
            <p className="text-sm text-ink-3">Sign in to continue</p>
          </div>
        </div>
        <LoginForm next={target} />
      </div>
    </div>
  );
}
