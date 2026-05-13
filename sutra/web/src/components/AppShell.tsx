import { Link } from "@tanstack/react-router";
import type { ReactNode } from "react";

export function AppShell({ children }: { children: ReactNode }) {
  return (
    <div className="min-h-screen flex flex-col">
      <header className="border-b">
        <div className="container flex items-center justify-between py-3">
          <Link to="/" className="font-semibold tracking-tight text-lg">
            Sutra
          </Link>
          <nav className="flex gap-4 text-sm text-muted-foreground">
            <Link to="/" className="hover:text-foreground" activeProps={{ className: "text-foreground" }}>
              Sweeps
            </Link>
            <Link to="/plots" className="hover:text-foreground" activeProps={{ className: "text-foreground" }}>
              Plots
            </Link>
          </nav>
        </div>
      </header>
      <main className="flex-1 container py-6">{children}</main>
    </div>
  );
}
