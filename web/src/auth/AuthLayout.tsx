import type { ReactNode } from "react";
import { BrandLockup } from "../components/BrandMark";

interface AuthLayoutProps {
  title: string;
  intro: string;
  children: ReactNode;
}

// Shared frame for the Setup and Sign In screens: one column, no navigation.
export function AuthLayout({ title, intro, children }: AuthLayoutProps) {
  return (
    <main className="auth-page">
      <BrandLockup className="auth-brand" />
      <div className="auth-card">
        <h1 className="page-title">{title}</h1>
        <p className="caption">{intro}</p>
        {children}
      </div>
    </main>
  );
}
