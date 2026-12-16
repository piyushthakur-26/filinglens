"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { GithubIcon } from "@/components/github-icon";
import { Wordmark } from "@/components/logo";
import { ThemeToggle } from "@/components/theme-toggle";
import { Button } from "@/components/ui/button";
import { GITHUB_URL } from "@/lib/config";
import { cn } from "@/lib/utils";

const NAV = [
  { href: "/research", label: "Research" },
  { href: "/evals", label: "Evals" },
  { href: "/about", label: "About" },
];

export function SiteHeader({ className }: { className?: string }) {
  const pathname = usePathname();
  return (
    <header
      className={cn(
        "bg-background/80 supports-[backdrop-filter]:bg-background/70 sticky top-0 z-30 border-b backdrop-blur",
        className,
      )}
    >
      <div className="mx-auto flex h-14 max-w-7xl items-center gap-3 px-3 sm:gap-6 sm:px-6">
        <Link href="/" aria-label="FilingLens home" className="shrink-0 rounded-md">
          <Wordmark />
        </Link>
        <nav aria-label="Main" className="flex min-w-0 items-center gap-0.5 text-sm sm:gap-1">
          {NAV.map((item) => {
            const active = pathname === item.href || pathname.startsWith(`${item.href}/`);
            return (
              <Link
                key={item.href}
                href={item.href}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "text-muted-foreground hover:text-foreground rounded-md px-2 py-1.5 transition-colors sm:px-2.5",
                  active && "bg-muted text-foreground",
                )}
              >
                {item.label}
              </Link>
            );
          })}
        </nav>
        <div className="ml-auto flex shrink-0 items-center gap-1">
          <Button variant="ghost" size="icon-sm" asChild className="hidden sm:inline-flex">
            <a href={GITHUB_URL} target="_blank" rel="noreferrer" aria-label="FilingLens on GitHub">
              <GithubIcon className="size-4" />
            </a>
          </Button>
          <ThemeToggle />
        </div>
      </div>
    </header>
  );
}
