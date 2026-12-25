/**
 * Your profile: content preferences, folders, and the shelf.
 *
 * Signed out this is a pitch rather than a redirect. Bouncing a guest to
 * sign up would lose the one thing that makes signing up make sense - seeing
 * what the page would hold.
 *
 * The preferences are the onboarding quiz's answers. Changing them opens the same
 * window, prefilled; clearing them is a separate button, because the quiz itself
 * asks for at least one area.
 */

import { usePageMeta } from "@/lib/usePageMeta";
import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";

import { ArticleCard } from "@/features/feed/ArticleCard";
import { SKELETON_GRID, SKELETON_TILE } from "@/features/feed/styles";
import { NO_ANSWERS } from "@/features/onboarding/rules";
import { useOnboarding } from "@/features/onboarding/OnboardingProvider";
import { readerInitials, useReader } from "@/features/reader/auth";
import { useLoginPopup } from "@/features/shell/LoginPopup";
import { useToast } from "@/features/shell/toast";
import {
  CHECKBOX,
  CHECKBOX_LABEL,
  CHECKBOX_ROW,
  CHIP_COUNT,
  CHIP_ROW,
  DANGER_BUTTON,
  DATA_ACTIONS,
  DATA_BODY,
  DATA_SECTION,
  DATA_TITLE,
  DELETE_FORM,
  FIELD,
  FORM_ERROR,
  FORM_NOTE,
  EMPTY_SHELF,
  EMPTY_SHELF_BODY,
  EMPTY_SHELF_TITLE,
  FIELD_LABEL,
  GUEST_BODY,
  GUEST_CARD,
  GUEST_TITLE,
  NEW_FOLDER_ACTION,
  NEW_FOLDER_INPUT,
  NEW_FOLDER_ROW,
  PAGE_BACK_LINK,
  PROFILE_AVATAR,
  PROFILE_HEAD,
  PROFILE_IDENTITY,
  PROFILE_META,
  PROFILE_NAME,
  SUBMIT_BUTTON,
  TEXTAREA,
  WIDE_PAGE,
  chip,
} from "@/features/shell/pageStyles";
import { PILL_BUTTON } from "@/features/feed/styles";
import {
  createFolder,
  deleteAccount,
  exportMyData,
  fetchSaved,
  readerKeys,
  resendVerification,
  submitContact,
} from "@/lib/api/reader";
import { ApiError } from "@/lib/api/client";
import { fetchQuiz } from "@/lib/api/onboarding";

export function YouRoute() {
  usePageMeta("Your account");
  const { reader, status, signedIn, logout } = useReader();
  const [folderId, setFolderId] = useState<string | null>(null);
  const [newFolder, setNewFolder] = useState("");
  const flash = useToast();
  const queryClient = useQueryClient();
  const navigate = useNavigate();

  const saved = useQuery({
    queryKey: readerKeys.savedIn(folderId),
    queryFn: () => fetchSaved(folderId),
    enabled: signedIn,
  });

  const addFolder = useMutation({
    mutationFn: (name: string) => createFolder(name),
    onSuccess: (folder) => {
      setNewFolder("");
      setFolderId(folder.id);
      flash(`Folder “${folder.name}” created`);
      void queryClient.invalidateQueries({ queryKey: readerKeys.saved });
      void queryClient.invalidateQueries({ queryKey: readerKeys.folders });
    },
    onError: (caught) =>
      flash(
        caught instanceof ApiError && caught.status === 409
          ? "You already have a folder with that name"
          : "Could not create that folder",
      ),
  });

  if (status === "loading") return null;

  if (!signedIn) return <GuestState />;

  const folders = saved.data?.folders ?? [];
  const items = saved.data?.items ?? [];

  return (
    <main className={WIDE_PAGE}>
      <Link to="/" className={PAGE_BACK_LINK}>
        ← Feed
      </Link>

      <div className={PROFILE_HEAD}>
        <div className={PROFILE_IDENTITY}>
          <span className={PROFILE_AVATAR}>{readerInitials(reader)}</span>
          <div>
            <h1 className={PROFILE_NAME}>{reader?.displayName}</h1>
            <div className={PROFILE_META}>
              {reader?.personalised ? "Personalised feed" : "Feed is newest first"}
              {reader?.newsletter ? ", newsletter on" : ""}
            </div>
          </div>
        </div>

        <button
          onClick={() => {
            logout();
            navigate("/");
          }}
          className={PILL_BUTTON}
        >
          Sign out
        </button>
      </div>

      <ContentPreferences />

      <div className={FIELD_LABEL}>Folders</div>
      <div className={CHIP_ROW}>
        <button
          onClick={() => setFolderId(null)}
          aria-pressed={folderId === null}
          className={chip(folderId === null)}
        >
          <span>Everything</span>
          <span className={CHIP_COUNT}>
            {folders.reduce((total, folder) => total + folder.count, 0)}
          </span>
        </button>
        {folders.map((folder) => (
          <button
            key={folder.id}
            onClick={() => setFolderId(folder.id)}
            aria-pressed={folderId === folder.id}
            className={chip(folderId === folder.id)}
          >
            <span>{folder.name}</span>
            <span className={CHIP_COUNT}>{folder.count}</span>
          </button>
        ))}
      </div>

      <div className={NEW_FOLDER_ROW}>
        <input
          value={newFolder}
          onChange={(event) => setNewFolder(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && newFolder.trim()) {
              addFolder.mutate(newFolder.trim());
            }
          }}
          placeholder="New folder name"
          aria-label="New folder name"
          className={NEW_FOLDER_INPUT}
        />
        <button
          onClick={() => newFolder.trim() && addFolder.mutate(newFolder.trim())}
          disabled={!newFolder.trim() || addFolder.isPending}
          className={NEW_FOLDER_ACTION}
        >
          + Add folder
        </button>
      </div>

      {saved.status === "pending" ? (
        <div className={SKELETON_GRID} aria-busy="true">
          {[220, 190, 250, 200].map((height, index) => (
            <div key={index} style={{ height }} className={SKELETON_TILE} />
          ))}
        </div>
      ) : items.length === 0 ? (
        <div className={EMPTY_SHELF}>
          <p className={EMPTY_SHELF_TITLE}>
            {folderId ? "This folder is empty." : "Nothing saved yet."}
          </p>
          <p className={EMPTY_SHELF_BODY}>
            Press Save on any tile in the feed and it lands in the folder you
            have open.
          </p>
        </div>
      ) : (
        /*
         * A plain CSS grid rather than the feed's virtualised masonry. A shelf
         * is a human-sized list - there is no infinite scroll to virtualise,
         * and masonic measures nodes on mount, which makes it the wrong tool
         * for a list that shrinks as you remove things from it.
         */
        <div className="grid grid-cols-[repeat(auto-fill,minmax(150px,1fr))] gap-3.5">
          {items.map((card) => (
            <ArticleCard key={card.slug} card={card} />
          ))}
        </div>
      )}

      <SuggestTopic />
      <YourData />
    </main>
  );
}

function ContentPreferences() {
  const { reader, saveQuiz } = useReader();
  const openQuiz = useOnboarding();
  const flash = useToast();
  const [busy, setBusy] = useState(false);
  const answered = reader?.personalised ?? false;

  async function clear() {
    setBusy(true);
    try {
      const { version } = await fetchQuiz();
      await saveQuiz({ onboardingVersion: version, ...NO_ANSWERS });
      flash("Answers cleared. Your feed is newest first");
    } catch {
      flash("Could not clear your answers. Try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="content-preferences" className="mb-10">
      <h2 id="content-preferences" className={DATA_TITLE}>
        Content preferences
      </h2>
      <p className={DATA_BODY}>
        {answered
          ? "Articles that fit what you picked come first in your feed. Nothing is hidden."
          : "Tell us what interests you and matching articles come first in your feed. Nothing is hidden."}
      </p>
      <div className={DATA_ACTIONS}>
        <button type="button" onClick={openQuiz} disabled={busy} className={PILL_BUTTON}>
          {answered ? "Edit preferences" : "Choose preferences"}
        </button>
        {/* Not tied to `answered`: a pick that is switched off orders nothing but is still
            stored. Not while the quiz is waiting: the server wants an answer first. */}
        {reader && !reader.onboardingRequired ? (
          <button
            type="button"
            onClick={() => void clear()}
            disabled={busy}
            className={PILL_BUTTON}
          >
            {busy ? "Clearing…" : "Clear my answers"}
          </button>
        ) : null}
      </div>
    </section>
  );
}

/**
 * Suggest a topic - for signed-in readers only, sent as the account.
 *
 * The suggestion lands in the editorial inbox like any message; it never starts
 * an article on its own, and the copy says so. A link or a description is
 * needed, either will do: the post that prompted it is often the quickest way
 * to see what people are being told.
 */
function SuggestTopic() {
  const { reader } = useReader();
  const flash = useToast();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    const link = String(form.get("link") ?? "").trim();
    const note = String(form.get("note") ?? "").trim();
    if (!link && !note) return setError("Add a link, or tell us what to look into.");
    if (!formElement.checkValidity()) {
      return setError("Paste the full link, starting with https://");
    }

    setBusy(true);
    try {
      await submitContact({
        kind: "topic",
        // The server uses the account's own; sent because the payload needs them.
        name: reader?.displayName ?? "",
        email: reader?.email ?? "",
        link: link || null,
        note,
      });
      formElement.reset();
      flash("Thanks, your topic is with the editorial team");
    } catch (caught) {
      setError(
        caught instanceof ApiError && caught.status === 429
          ? "That is a lot of messages from one place. Try again in a few minutes."
          : "Could not send that. Try again.",
      );
    } finally {
      setBusy(false);
    }
  }

  // Signup takes any address, so a suggestion goes out under it only once the
  // reader has opened the link mailed there. The server enforces the same.
  if (reader && !reader.emailVerified) {
    return (
      <section className={DATA_SECTION} aria-labelledby="suggest-topic">
        <h2 id="suggest-topic" className={DATA_TITLE}>
          Suggest a topic
        </h2>
        <p className={DATA_BODY}>
          Confirm your email first: we sent a link to {reader.email}. Suggestions are
          sent under your address, so we check it is yours.
        </p>
        <button
          type="button"
          disabled={busy}
          className={SUBMIT_BUTTON}
          onClick={() => {
            setBusy(true);
            resendVerification()
              .then(
                () => flash("Sent. Check your inbox for the link"),
                () => setError("Could not send it. Try again in a few minutes."),
              )
              .finally(() => setBusy(false));
          }}
        >
          Send the link again →
        </button>
        {error ? (
          <p role="alert" className={FORM_ERROR}>
            {error}
          </p>
        ) : null}
      </section>
    );
  }

  return (
    <section className={DATA_SECTION} aria-labelledby="suggest-topic">
      <h2 id="suggest-topic" className={DATA_TITLE}>
        Suggest a topic
      </h2>
      <p className={DATA_BODY}>
        A claim you keep seeing, a video, or a question you want checked against the
        research. A person on the editorial team reads every suggestion and decides what
        gets researched.
      </p>
      <form onSubmit={onSubmit} noValidate className="max-w-[640px]">
        <label className="mb-3.5 block">
          <span className={`${FIELD_LABEL} pl-[10px]`}>Link (optional)</span>
          <input
            name="link"
            type="url"
            maxLength={2000}
            placeholder="A post, video or article URL"
            className={FIELD}
          />
        </label>
        <label className="mb-5 block">
          <span className={`${FIELD_LABEL} pl-[10px]`}>What should we look into?</span>
          <textarea
            name="note"
            maxLength={4000}
            rows={4}
            placeholder="Describe it in a sentence or two"
            className={TEXTAREA}
          />
        </label>
        <button type="submit" disabled={busy} className={SUBMIT_BUTTON}>
          {busy ? "Sending…" : "Suggest it →"}
        </button>
        {error ? (
          <p role="alert" className={FORM_ERROR}>
            {error}
          </p>
        ) : null}
        <p className={FORM_NOTE}>Sent as {reader?.email}, so we can reply.</p>
      </form>
    </section>
  );
}

/**
 * The newsletter choice, a copy of the account, and erasure - the controls the
 * privacy policy promises are here.
 *
 * The newsletter box is the withdrawal half of the opt-in at sign-up: consent
 * has to be as easy to take back as it was to give (GDPR Art 7(3)), and before
 * this the profile only *displayed* "newsletter on".
 *
 * Deletion asks for the password, not a `window.confirm`: a bearer token sits in
 * localStorage for thirty days, and anyone at an unlocked browser could
 * otherwise erase the account with two clicks. The server checks it again and
 * throttles wrong guesses like a login.
 */
function YourData() {
  const { reader, update, logout } = useReader();
  const flash = useToast();
  const navigate = useNavigate();
  const [confirming, setConfirming] = useState(false);
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<"export" | "delete" | null>(null);

  async function onNewsletter(next: boolean) {
    await update({ newsletter: next });
    flash(next ? "Newsletter on" : "Newsletter off, we will not email you");
  }

  async function onExport() {
    setBusy("export");
    try {
      const data = await exportMyData();
      const url = URL.createObjectURL(
        new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }),
      );
      const link = document.createElement("a");
      link.href = url;
      link.download = "youth-account-data.json";
      link.click();
      URL.revokeObjectURL(url);
    } catch {
      flash("Could not prepare your data. Try again.");
    } finally {
      setBusy(null);
    }
  }

  async function onDelete(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setBusy("delete");
    try {
      await deleteAccount(password);
      logout();
      flash("Your account and everything in it have been deleted");
      navigate("/");
    } catch (caught) {
      setError(
        caught instanceof ApiError && caught.status === 403
          ? "That password is not right."
          : caught instanceof ApiError && caught.status === 429
            ? "Too many attempts. Try again in a few minutes."
            : "Something went wrong. Your account was not deleted.",
      );
      setBusy(null);
    }
  }

  return (
    <section className={DATA_SECTION} aria-labelledby="your-data">
      <h2 id="your-data" className={DATA_TITLE}>
        Your account and data
      </h2>
      <p className={DATA_BODY}>
        Signed in as {reader?.email}. See the{" "}
        <Link to="/privacy" className="underline">
          privacy policy
        </Link>{" "}
        for what we keep and why.
      </p>

      <label className={`${CHECKBOX_ROW} mb-6`}>
        <input
          type="checkbox"
          checked={reader?.newsletter ?? false}
          onChange={(event) => void onNewsletter(event.target.checked)}
          className={CHECKBOX}
        />
        <span className={CHECKBOX_LABEL}>
          Weekly newsletter. We are not sending it yet; this records whether you
          want it.
        </span>
      </label>

      <div className={DATA_ACTIONS}>
        <button
          type="button"
          onClick={() => void onExport()}
          disabled={busy !== null}
          className={PILL_BUTTON}
        >
          {busy === "export" ? "Preparing…" : "Download my data"}
        </button>
        {confirming ? null : (
          <button
            type="button"
            onClick={() => setConfirming(true)}
            className={DANGER_BUTTON}
          >
            Delete my account
          </button>
        )}
      </div>

      {confirming ? (
        <form onSubmit={onDelete} className={DELETE_FORM}>
          <p className={DATA_BODY}>
            This erases your account, preferences, folders and saved articles straight away and
            cannot be undone. Enter your password to confirm.
          </p>
          <label>
            <span className={FIELD_LABEL}>Password</span>
            <input
              type="password"
              required
              autoComplete="current-password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              className={FIELD}
            />
          </label>
          {error ? (
            <p role="alert" className={FORM_ERROR}>
              {error}
            </p>
          ) : null}
          <div className={`${DATA_ACTIONS} mb-0 mt-4`}>
            <button
              type="submit"
              disabled={busy !== null || !password}
              className={DANGER_BUTTON}
            >
              {busy === "delete" ? "Deleting…" : "Delete everything"}
            </button>
            <button
              type="button"
              onClick={() => {
                setConfirming(false);
                setPassword("");
                setError(null);
              }}
              className={PILL_BUTTON}
            >
              Keep my account
            </button>
          </div>
        </form>
      ) : null}
    </section>
  );
}

function GuestState() {
  const openLogin = useLoginPopup();
  return (
    <main className={WIDE_PAGE}>
      <Link to="/" className={PAGE_BACK_LINK}>
        ← Feed
      </Link>

      <div className={PROFILE_HEAD}>
        <div className={PROFILE_IDENTITY}>
          <span className={PROFILE_AVATAR}>?</span>
          <div>
            <h1 className={PROFILE_NAME}>Guest</h1>
            <div className={PROFILE_META}>Not signed in</div>
          </div>
        </div>
      </div>

      <div className={GUEST_CARD}>
        <p className={GUEST_TITLE}>You are browsing as a guest.</p>
        <p className={GUEST_BODY}>
          Everything on the feed is readable without an account. An account
          keeps your folders across devices and moves what you care
          about to the top, without hiding anything else.
        </p>
        <button type="button" onClick={() => openLogin("signup")} className={PILL_BUTTON}>
          Create an account
        </button>
      </div>
    </main>
  );
}
