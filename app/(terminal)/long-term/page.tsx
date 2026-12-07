import type { Metadata } from "next";
import { Suspense } from "react";

import { LongTermView } from "@/components/long-term/LongTermView";
import { requestMessages } from "@/lib/i18n/request";

export async function generateMetadata(): Promise<Metadata> {
  const { t } = await requestMessages();
  return { title: t.longterm.title, description: t.meta.longtermDescription };
}

/** LT: what holding for years looked like, a year's risk by volatility, the constituents' risk profile and a basket. */
export default function LongTermPage() {
  return (
    <Suspense>
      <LongTermView />
    </Suspense>
  );
}
