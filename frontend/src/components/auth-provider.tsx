"use client";

import { usePathname, useRouter } from "next/navigation";
import { createContext, type ReactNode, useCallback, useContext, useEffect, useState } from "react";

import { api, type Me, type Membership, onUnauthorized, unwrap } from "@/lib/api/client";

type AuthContextValue = {
  user: Me;
  /** The organization this session works in, with the user's role there; none if they have none. */
  membership: Membership | undefined;
  /** Owner or admin of the active organization: may delete calls and manage members. */
  canManage: boolean;
  /** Owner of the active organization: may also grant the owner role. */
  isOwner: boolean;
  switchOrganization: (organizationId: string) => Promise<void>;
  /** Reload the user (for example after renaming the organization). */
  refresh: () => Promise<void>;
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
  const [user, setUser] = useState<Me | null>(null);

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

  const switchOrganization = useCallback(async (organizationId: string) => {
    setUser(
      unwrap(await api.POST("/api/auth/active-organization", { body: { organization_id: organizationId } })),
    );
  }, []);

  const refresh = useCallback(async () => {
    setUser(unwrap(await api.GET("/api/auth/me")));
  }, []);

  const signOut = useCallback(async () => {
    unwrap(await api.POST("/api/auth/logout"));
    router.replace("/login");
  }, [router]);

  if (!user) {
    return (
      <div className="flex min-h-screen items-center justify-center text-sm text-ink-3">
        Loading…
      </div>
    );
  }
  const membership = user.organizations.find((m) => m.organization.id === user.active_organization_id);
  const role = membership?.role;
  return (
    <AuthContext.Provider
      value={{
        user,
        membership,
        canManage: role === "owner" || role === "admin",
        isOwner: role === "owner",
        switchOrganization,
        refresh,
        signOut,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}
