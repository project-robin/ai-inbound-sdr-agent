import type { Metadata } from "next";
import { Plus_Jakarta_Sans } from "next/font/google";
import "./globals.css";

const plusJakarta = Plus_Jakarta_Sans({
  variable: "--font-sans",
  subsets: ["latin"],
  weight: ["400", "500", "600", "700"],
});

export const metadata: Metadata = {
  title: "EdgeScale Inbound SDR | Autonomous Lead Qualifier",
  description:
    "Autonomous inbound lead qualification, two-layer citation verification, CRM routing, and Slack human-in-the-loop approval.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className={plusJakarta.variable}>
      <body className="min-h-screen bg-[#f7f8fa] text-[#111318] antialiased selection:bg-[#dbeafe] selection:text-[#111318]">
        {children}
      </body>
    </html>
  );
}
