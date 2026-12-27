import { AppShell } from "@/components/app-shell";
import { AuthProvider } from "@/components/auth-provider";
import { ConfirmProvider } from "@/components/confirm";
import { ToastProvider } from "@/components/toast";
import { CallProvider } from "@/features/console/call-provider";

export default function AuthenticatedLayout({ children }: LayoutProps<"/">) {
  return (
    <AuthProvider>
      <ToastProvider>
        <ConfirmProvider>
          <CallProvider>
            <AppShell>{children}</AppShell>
          </CallProvider>
        </ConfirmProvider>
      </ToastProvider>
    </AuthProvider>
  );
}
