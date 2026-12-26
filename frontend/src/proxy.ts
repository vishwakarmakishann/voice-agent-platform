/**
 * Sends visitors without a session cookie straight to /login, before any page renders.
 *
 * This only checks that the cookie exists; the API validates it on every request, and the
 * client-side AuthProvider still handles expired sessions. It is a UX shortcut, not the security
 * boundary.
 */
import { type NextRequest, NextResponse } from "next/server";

const SESSION_COOKIE = process.env.SESSION_COOKIE_NAME ?? "vp_session";

export function proxy(request: NextRequest) {
  const { pathname, search } = request.nextUrl;
  // /login is never redirected: a cookie can exist but be expired, and sending such a visitor
  // away from /login would loop with the client-side check.
  if (pathname === "/login") return NextResponse.next();
  if (!request.cookies.has(SESSION_COOKIE)) {
    const login = new URL("/login", request.url);
    login.searchParams.set("next", `${pathname}${search}`);
    return NextResponse.redirect(login);
  }
  return NextResponse.next();
}

export const config = {
  // Pages only: not the API proxy, Next.js assets, the generated app icons or files with an
  // extension (the manifest included): the install prompt fetches those before signing in.
  matcher: ["/((?!api/|_next/|icon/|apple-icon|.*\\..*).*)"],
};
