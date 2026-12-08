import "@xyflow/react/dist/style.css";
import "./globals.css";
import type { ReactNode } from "react";

export const metadata = { title: "Case desk · assistive-device funding", description: "Evidence, rules and gaps for disputed assistive-device funding claims. A person makes the decision.", icons: { icon: "data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'><rect width='32' height='32' rx='8' fill='%23125c4e'/><path d='M9 17l5 5 9-12' fill='none' stroke='white' stroke-width='3'/></svg>" } };

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
