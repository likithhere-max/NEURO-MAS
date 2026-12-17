import "./globals.css";
import type { Metadata } from "next";
import AppShell from "@/components/AppShell";
import DemoBanner from "@/components/DemoBanner";

export const metadata: Metadata = {
  title: "NEURO-MAS | Neurological care decision support",
  description: "A Multi-Agent Collaborative System for Autonomous and Personalized Neurological Healthcare",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <AppShell>{children}</AppShell>
        <DemoBanner />
      </body>
    </html>
  );
}
