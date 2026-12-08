import type { Metadata } from "next";

import { PortfolioView } from "@/components/portfolio/PortfolioView";
import { requestMessages } from "@/lib/i18n/request";

export async function generateMetadata(): Promise<Metadata> {
  const { t } = await requestMessages();
  return { title: t.port.title };
}

// The tab (?tab=overview|exposure|risk|correlation|advice) is read on the client with useSearchParams, so client-side
// navigation to /portfolio?tab=correlation (the CORR function code) switches tabs on a page that is already open.
export default function PortfolioPage() {
  return <PortfolioView />;
}
