import "./globals.css";
import Link from "next/link";
import type { ReactNode } from "react";

export const metadata = { title: "FrameScope", description: "Frametime regression detection" };

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>
        <header className="top">
          <strong>FrameScope</strong>
          <nav>
            <Link href="/">Compare</Link>
            <Link href="/trends">Trends</Link>
          </nav>
        </header>
        <main>{children}</main>
      </body>
    </html>
  );
}
