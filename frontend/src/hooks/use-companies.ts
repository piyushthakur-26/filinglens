"use client";

import { useEffect, useState } from "react";

import { api } from "@/lib/api";
import type { Company, ExampleQuestion } from "@/lib/types";

const RETRIES = 8;
const RETRY_MS = 8000;

/** Companies + example questions, fetched once per page; tolerant of a sleeping backend. */
export function useCorpus() {
  const [companies, setCompanies] = useState<Company[] | null>(null);
  const [examples, setExamples] = useState<ExampleQuestion[] | null>(null);
  const [error, setError] = useState(false);

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    // A free-tier API sleeps when idle and takes up to ~a minute to wake: keep retrying for ~2 minutes.
    const load = (attempt: number) => {
      Promise.all([api.companies(), api.examples()])
        .then(([c, e]) => {
          if (cancelled) return;
          setCompanies(c);
          setExamples(e);
          setError(false);
        })
        .catch(() => {
          if (cancelled) return;
          setError(true);
          if (attempt < RETRIES) timer = setTimeout(() => load(attempt + 1), RETRY_MS);
        });
    };
    load(0);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, []);

  return { companies, examples, error };
}
