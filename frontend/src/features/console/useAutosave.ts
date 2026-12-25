/**
 * Debounced autosave for the article editor.
 *
 * Writes to edited_content only; original_content is never in the payload and
 * the DB rejects any attempt to change it. That split is what gives the audit
 * trail its meaning - "what the model wrote vs. what went live" is only true
 * if one side genuinely cannot be rewritten.
 *
 * Design notes:
 *   - 800ms debounce: long enough that mid-sentence typing doesn't generate a
 *     request per keystroke, short enough that a reviewer closing the tab
 *     rarely loses a thought.
 *   - Flush on unmount and on `visibilitychange` - the tab-close case is where
 *     lost work is most annoying and least recoverable.
 *   - No validation here. Failing a reviewer's autosave mid-sentence because a
 *     citation is momentarily orphaned would be hostile; validation runs at
 *     approve time, where it blocks publication rather than typing.
 *   - On error the pending document is **kept**, not dropped, and the state
 *     goes to "error" so the UI can block Approve while edits are unsaved.
 *   - Each save names the document it started from. A 412 means another
 *     reviewer saved since: state "conflict", no retry, Approve stays blocked.
 *     Retrying would overwrite their edit with this older copy.
 */

import { useCallback, useEffect, useRef, useState } from "react";

import { ApiError } from "@/lib/api/client";
import { saveContent } from "@/lib/api/console";
import type { TipTapDoc } from "@/types/api";

const DEBOUNCE_MS = 800;

export type SaveState = "idle" | "saving" | "saved" | "error" | "conflict";

export interface Autosave {
  state: SaveState;
  schedule: (doc: TipTapDoc) => void;
  /**
   * Persist immediately. Resolves `true` when nothing is left pending.
   *
   * The boolean exists because `state` is React state: a caller that awaits
   * `flush()` still holds the value from its own render and cannot tell
   * whether the save it just awaited actually landed.
   */
  flush: () => Promise<boolean>;
}

/** `loaded` is the server's edited content (null if unedited); undefined while loading. */
export function useAutosave(
  articleId: string,
  loaded: TipTapDoc | null | undefined,
  /** Where the save goes: a draft's edits, or a published article's correction. */
  save: typeof saveContent = saveContent,
): Autosave {
  const [state, setState] = useState<SaveState>("idle");

  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pending = useRef<TipTapDoc | null>(null);
  const running = useRef<Promise<boolean> | null>(null);
  const base = useRef<TipTapDoc | null>(loaded ?? null);
  const conflicted = useRef(false);

  // A (re)loaded document replaces the editor's content, so it is the new base,
  // and nothing typed before it is still on screen to save. Keeping `pending`
  // here let the older copy overwrite the reload it had conflicted with.
  useEffect(() => {
    if (loaded === undefined) return;
    base.current = loaded;
    conflicted.current = false;
    pending.current = null;
    if (timer.current) clearTimeout(timer.current);
    setState("idle");
  }, [loaded]);

  const flush = useCallback(async () => {
    if (timer.current) {
      clearTimeout(timer.current);
      timer.current = null;
    }
    // One save at a time. What was typed during it is still pending, so its turn
    // comes next, and a caller is never told "not saved" about a save under way.
    while (running.current) await running.current;
    const doc = pending.current;
    if (!doc) return true;
    if (conflicted.current) return false;

    const saveOnce = async () => {
      setState("saving");
      try {
        await save(articleId, doc, base.current);
        base.current = doc;
        // Newer typing keeps the state at "saving": its own flush sends it.
        if (pending.current !== doc) return pending.current === null;
        pending.current = null;
        setState("saved");
        return true;
      } catch (error) {
        // Keep `pending` so the next schedule() or flush() retries the edit
        // rather than silently discarding the reviewer's work.
        if (error instanceof ApiError && error.status === 412) {
          conflicted.current = true;
          setState("conflict");
        } else {
          setState("error");
        }
        return false;
      } finally {
        running.current = null;
      }
    };
    running.current = saveOnce();
    return running.current;
  }, [articleId, save]);

  const schedule = useCallback(
    (doc: TipTapDoc) => {
      pending.current = doc;
      if (conflicted.current) return;
      setState("saving");
      if (timer.current) clearTimeout(timer.current);
      timer.current = setTimeout(() => void flush(), DEBOUNCE_MS);
    },
    [flush],
  );

  useEffect(() => {
    const onVisibilityChange = () => {
      if (document.visibilityState === "hidden") void flush();
    };
    document.addEventListener("visibilitychange", onVisibilityChange);
    return () => {
      document.removeEventListener("visibilitychange", onVisibilityChange);
      if (timer.current) clearTimeout(timer.current);
      void flush();
    };
  }, [flush]);

  return { state, schedule, flush };
}
