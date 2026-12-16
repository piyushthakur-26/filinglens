import Link from "next/link";

import { GithubIcon } from "@/components/github-icon";
import { Wordmark } from "@/components/logo";
import { DISCLAIMER, GITHUB_URL } from "@/lib/config";

export function SiteFooter() {
  return (
    <footer className="border-t">
      <div className="text-muted-foreground mx-auto flex max-w-7xl flex-col gap-4 px-4 py-8 text-sm sm:flex-row sm:items-center sm:px-6">
        <Wordmark className="text-foreground" />
        <p className="sm:ml-4">
          {DISCLAIMER} Answers come only from companies&apos; published annual reports.
        </p>
        <div className="flex items-center gap-4 sm:ml-auto">
          <Link href="/about" className="hover:text-foreground">
            How it works
          </Link>
          <Link href="/evals" className="hover:text-foreground">
            Evals
          </Link>
          <a
            href={GITHUB_URL}
            target="_blank"
            rel="noreferrer"
            className="hover:text-foreground inline-flex items-center gap-1.5"
          >
            <GithubIcon className="size-4" /> GitHub
          </a>
        </div>
      </div>
    </footer>
  );
}
