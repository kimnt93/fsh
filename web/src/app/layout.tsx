import type { Metadata } from "next";
import { Header } from "@/components/Header";
import { TopLoader } from "@/components/Loading";
import "./globals.css";

export const metadata: Metadata = {
  title: "fsh — Financial Social Intelligence Network",
  description:
    "The people who publish knowledge about financial markets and economics, what they said (Knowledge Cards with citations), and where to find them.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className="h-full antialiased dark">
      <body className="min-h-full flex flex-col bg-[#09090b] text-zinc-100 selection:bg-emerald-500/20 selection:text-emerald-400">
        <TopLoader />
        <Header />
        <main className="flex-1 pb-16">{children}</main>
        <footer className="border-t border-zinc-900 bg-zinc-950 py-6 px-4 text-center text-xs font-mono text-zinc-600">
          fsh v2 • SQLite FTS5 + Knowledge Cards • Agent Skills Specification
        </footer>
      </body>
    </html>
  );
}
