/**
 * "Continue with Google", for the sign-in popup.
 *
 * Google's own button, from Google Identity Services: it is drawn by Google in
 * an iframe, so its look is theirs, which is also what their branding rules ask
 * for. It hands back an ID token; `/api/readers/google` checks it and signs the
 * reader in, creating the account the first time.
 *
 * Renders nothing until the backend reports a Client ID (`GOOGLE_CLIENT_ID`),
 * and Google's script is loaded only then, when the popup is open, never on
 * every page view.
 */

import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { Link } from "react-router-dom";

import { FORM_NOTE } from "@/features/shell/pageStyles";
import { googleClientId } from "@/lib/api/reader";

interface GoogleIdentityServices {
  accounts: {
    id: {
      initialize(options: {
        client_id: string;
        callback: (response: { credential: string }) => void;
      }): void;
      renderButton(parent: HTMLElement, options: Record<string, string | number>): void;
    };
  };
}

declare global {
  interface Window {
    google?: GoogleIdentityServices;
  }
}

let loading: Promise<void> | null = null;

function loadGoogle(): Promise<void> {
  loading ??= new Promise<void>((resolve, reject) => {
    const tag = document.createElement("script");
    tag.src = "https://accounts.google.com/gsi/client";
    tag.async = true;
    tag.onload = () => resolve();
    tag.onerror = () => {
      loading = null; // let the next opening try again
      tag.remove();
      reject(new Error("Google sign-in did not load"));
    };
    document.head.append(tag);
  });
  return loading;
}

/** Null until the backend reports a Client ID; one request, shared by both components. */
function useGoogleClientId(): string | null | undefined {
  return useQuery({ queryKey: ["readers", "google"], queryFn: googleClientId, staleTime: Infinity })
    .data;
}

export function GoogleButton({
  onCredential,
  onError,
}: {
  onCredential: (credential: string) => void;
  onError: (message: string) => void;
}) {
  const clientId = useGoogleClientId();
  const slot = useRef<HTMLDivElement>(null);
  // Read through a ref, so a re-render does not redraw Google's button.
  const handlers = useRef({ onCredential, onError });
  handlers.current = { onCredential, onError };

  useEffect(() => {
    if (!clientId) return;
    let live = true;
    loadGoogle().then(
      () => {
        const google = window.google;
        if (!live || !slot.current || !google) return;
        google.accounts.id.initialize({
          client_id: clientId,
          callback: ({ credential }) => handlers.current.onCredential(credential),
        });
        google.accounts.id.renderButton(slot.current, {
          type: "standard",
          theme: "outline",
          size: "large",
          shape: "pill",
          text: "continue_with",
          // The site is English; unset, Google follows the browser language.
          locale: "en",
          // Google's maximum; the button takes no CSS width.
          width: Math.min(slot.current.offsetWidth || 320, 400),
        });
      },
      () => {
        if (live) {
          handlers.current.onError(
            "Google sign-in did not load. Check your connection, or use your password.",
          );
        }
      },
    );
    return () => {
      live = false;
    };
  }, [clientId]);

  if (!clientId) return null;

  return (
    <div className="space-y-3">
      <div ref={slot} className="flex min-h-[44px] justify-center" />
      <div className="flex items-center gap-3 font-body text-label-sm uppercase tracking-[0.13em] text-ink-3">
        <span className="h-px flex-1 bg-current opacity-30" />
        or with your password
        <span className="h-px flex-1 bg-current opacity-30" />
      </div>
    </div>
  );
}

/**
 * The notice at the point of collection, as on the sign-up form: a first Google sign-in
 * creates an account, and the onboarding quiz that follows shows no notice of its own.
 * Shown at the foot of the popup, only when Google is on.
 */
export function GoogleNotice({ onLeave }: { onLeave: () => void }) {
  if (!useGoogleClientId()) return null;
  return (
    <p className={FORM_NOTE}>
      New here? Continuing with Google creates your account from your Google name and email.
      An optional quiz follows; its answers only order your feed, and some can hint at your
      health. By continuing you agree to the{" "}
      <Link to="/terms" onClick={onLeave} className="underline">
        terms
      </Link>
      ; see the{" "}
      <Link to="/privacy" onClick={onLeave} className="underline">
        privacy policy
      </Link>
      .
    </p>
  );
}
