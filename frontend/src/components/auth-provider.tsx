"use client";

import { usePathname, useRouter } from "next/navigation";
import { createContext, type ReactNode, useCallback, useContext, useEffect, useState } from "react";

import { api, onUnauthorized, unwrap, type User } from "@/lib/api/client";

type AuthContextValue = {
  user: User;
  isAdmin: boolean;
  signOut: () => Promise<void>;
};

const AuthContext = createContext<AuthContextValue | null>(null);

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used inside <AuthProvider>");
  return value;
}

/** Loads the signed-in user; sends visitors without a valid session to /login. */
export function AuthProvider({ children }: { children: ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const [user, setUser] = useState<User | null>(null);

  const redirectToLogin = useCallback(() => {
    router.replace(`/login?next=${encodeURIComponent(pathname)}`);
  }, [router, pathname]);

  useEffect(() => {
    let active = true;
    api.GET("/api/auth/me").then(
      (result) => {
        if (!active) return;
        if (result.response.ok && result.data) setUser(result.data);
        else redirectToLogin();
      },
      () => active && redirectToLogin(),
    );
    const unsubscribe = onUnauthorized(redirectToLogin);
    return () => {
      active = false;
      unsubscribe();
    };
  }, [redirectToLogin]);

  const signOut = useCallback(async () => {
    unwrap(await api.POST("/api/auth/logout"));
    router.replace("/login");
  }, [router]);

  if (!user) {
    return (
      <div className="flex min-h-screen items-center justify-center text-sm text-slate-500">
        Loading…
      </div>
    );
  }
  return (
    <AuthContext.Provider value={{ user, isAdmin: user.role === "admin", signOut }}>
      {children}
    </AuthContext.Provider>
  );
}
