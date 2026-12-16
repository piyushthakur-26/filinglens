"use client";

import { useEffect, useState } from "react";

import { api } from "@/lib/api";
import type { Company, ExampleQuestion } from "@/lib/types";

/** Companies + example questions, fetched once per page; tolerant of a sleeping backend. */
export function useCorpus() {
  const [companies, setCompanies] = useState<Company[] | null>(null);
  const [examples, setExamples] = useState<ExampleQuestion[] | null>(null);
  const [error, setError] = useState(false);

  useEffect(() => {
    let cancelled = false;
    Promise.all([api.companies(), api.examples()])
      .then(([c, e]) => {
        if (cancelled) return;
        setCompanies(c);
        setExamples(e);
      })
      .catch(() => !cancelled && setError(true));
    return () => {
      cancelled = true;
    };
  }, []);

  return { companies, examples, error };
}
