import { AppShell } from "@/components/app-shell";
import { AuthProvider } from "@/components/auth-provider";
import { CallProvider } from "@/features/console/call-provider";

export default function AuthenticatedLayout({ children }: LayoutProps<"/">) {
  return (
    <AuthProvider>
      <CallProvider>
        <AppShell>{children}</AppShell>
      </CallProvider>
    </AuthProvider>
  );
}
