import type { Metadata, Viewport } from "next";
import { Cormorant, Inter, IBM_Plex_Mono } from "next/font/google";
import "./globals.css";
import { AuthProvider } from "@/components/auth-provider";
import { BackendStatus } from "@/components/backend-status";
import { ServiceWorkerRegister } from "@/components/service-worker-register";
import { TopNav } from "@/components/top-nav";

const cormorant = Cormorant({
  subsets: ["latin"],
  display: "swap",
  variable: "--font-cormorant",
});

const inter = Inter({
  subsets: ["latin"],
  display: "swap",
  variable: "--font-inter",
});

const ibmPlexMono = IBM_Plex_Mono({
  weight: ["400", "500"],
  subsets: ["latin"],
  display: "swap",
  variable: "--font-ibm-plex-mono",
});

export const metadata: Metadata = {
  metadataBase: new URL("https://pocketproducer.vercel.app"),
  title: "Pocket Producer",
  description:
    "Capture musical ideas, find recordings that fit together, and develop them in Projects. Continue in Audiotool when you’re ready.",
  manifest: "/manifest.webmanifest",
  openGraph: {
    title: "Pocket Producer",
    description:
      "Group recordings and lyrics into projects. Listen to how the parts fit together.",
    url: "https://pocketproducer.vercel.app",
    siteName: "Pocket Producer",
    images: [{ url: "/og.png", width: 1200, height: 549 }],
    type: "website",
  },
  twitter: {
    card: "summary_large_image",
    title: "Pocket Producer",
    description:
      "Group recordings and lyrics into projects. Listen to how the parts fit together.",
    images: ["/og.png"],
  },
  appleWebApp: {
    capable: true,
    title: "Pocket Producer",
    statusBarStyle: "default",
  },
};

export const viewport: Viewport = {
  themeColor: "#fdfcfc",
  width: "device-width",
  initialScale: 1,
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className={`h-full antialiased ${cormorant.variable} ${inter.variable} ${ibmPlexMono.variable}`}>
      <body className="min-h-full flex flex-col bg-[#fdfcfc]">
        <AuthProvider>
          <ServiceWorkerRegister />
          <TopNav />
          <BackendStatus />
          <main className="flex-1 w-full">
            {children}
          </main>
          <footer className="text-center py-4 text-[11px] text-slate">
            <a href="/privacy" className="hover:text-gravel transition-colors">Privacy Policy</a>
          </footer>
        </AuthProvider>
      </body>
    </html>
  );
}
