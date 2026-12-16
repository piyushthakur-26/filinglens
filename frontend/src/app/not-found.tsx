import Link from "next/link";

import { SiteHeader } from "@/components/site-header";
import { Button } from "@/components/ui/button";

export default function NotFound() {
  return (
    <>
      <SiteHeader />
      <main id="main" className="mx-auto grid max-w-md place-items-center px-4 py-32 text-center">
        <p className="num text-primary text-sm">404</p>
        <h1 className="mt-2 text-2xl font-semibold">Page not found</h1>
        <p className="text-muted-foreground mt-2">That page isn&apos;t in our filings either.</p>
        <Button asChild className="mt-6">
          <Link href="/research">Ask a question</Link>
        </Button>
      </main>
    </>
  );
}
