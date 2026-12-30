import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { BrandLockup, BrandMark } from "../components/BrandMark";

interface AuthLayoutProps {
  title: string;
  intro: string;
  children: ReactNode;
}

// Shared frame for the Setup and Sign in screens: one column, no navigation.
export function AuthLayout({ title, intro, children }: AuthLayoutProps) {
  return (
    <main className="auth-page">
      <BrandMark className="auth-ring" />
      <Link to="/welcome" className="brand auth-brand" aria-label="About FinSight">
        <BrandLockup />
      </Link>
      <div className="auth-card">
        <h1 className="page-title">{title}</h1>
        <p className="caption">{intro}</p>
        {children}
      </div>
    </main>
  );
}
