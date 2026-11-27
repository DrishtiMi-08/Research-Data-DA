import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import Link from "next/link";
import { Nav } from "@/components/nav";
import { Providers } from "@/components/providers";
import "./globals.css";

// globals.css reads the body/heading font from --font-sans.
const geistSans = Geist({
  variable: "--font-sans",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: "Research Data Discovery",
  description: "Find the papers on your research topic, the datasets they used, and where to get them.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${geistSans.variable} ${geistMono.variable} h-full antialiased`}>
      <body className="flex min-h-full flex-col">
        <Providers>
          <Nav />
          <main className="mx-auto w-full max-w-5xl flex-1 px-4 py-6">{children}</main>
          <footer className="mx-auto w-full max-w-5xl px-4 py-4 text-xs text-muted-foreground">
            <Link href="/privacy" className="hover:underline">
              Privacy: what we store and who sees it
            </Link>
          </footer>
        </Providers>
      </body>
    </html>
  );
}
