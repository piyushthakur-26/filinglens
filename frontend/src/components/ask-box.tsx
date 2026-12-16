"use client";

import { ArrowUp, Loader2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

const MAX = 1000;

export function AskBox({
  onSubmit,
  busy = false,
  autoFocus = false,
  size = "default",
  placeholder = "Ask about revenue, margins, debt, growth, or what management said…",
  initialValue = "",
}: {
  onSubmit: (question: string) => void;
  busy?: boolean;
  autoFocus?: boolean;
  size?: "default" | "lg";
  placeholder?: string;
  initialValue?: string;
}) {
  const [value, setValue] = useState(initialValue);
  const ref = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`;
  }, [value]);

  const submit = () => {
    const q = value.trim();
    if (!q || busy || q.length > MAX) return;
    onSubmit(q);
    setValue("");
  };

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        submit();
      }}
      className={cn(
        "group bg-card focus-within:border-primary/60 relative flex items-end gap-2 rounded-2xl border shadow-sm transition-colors",
        size === "lg" ? "p-3 pl-5" : "p-2 pl-4",
      )}
    >
      <label htmlFor="ask" className="sr-only">
        Your question
      </label>
      <textarea
        id="ask"
        ref={ref}
        rows={1}
        value={value}
        autoFocus={autoFocus}
        maxLength={MAX + 200}
        placeholder={placeholder}
        onChange={(e) => setValue(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            submit();
          }
        }}
        className={cn(
          "placeholder:text-muted-foreground max-h-[200px] min-h-0 flex-1 resize-none bg-transparent py-2 leading-6 outline-none focus-visible:outline-none",
          size === "lg" ? "text-base" : "text-[15px]",
        )}
      />
      {value.length > MAX * 0.8 ? (
        <span
          className={cn("num mb-2.5 text-xs", value.length > MAX ? "text-danger" : "text-muted-foreground")}
        >
          {value.length}/{MAX}
        </span>
      ) : null}
      <Button
        type="submit"
        size="icon"
        disabled={!value.trim() || busy || value.length > MAX}
        aria-label="Ask"
        className="rounded-xl"
      >
        {busy ? <Loader2 className="animate-spin" /> : <ArrowUp />}
      </Button>
    </form>
  );
}
