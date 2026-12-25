/**
 * The review screen: editor and evidence side by side.
 *
 * This is where invariant #1 is actually exercised - the one place in the
 * product where a human decides something goes live. Three things it must
 * never do:
 *
 *   - Offer Approve on anything that is not `pending_review`. The server
 *     enforces this, but showing a button that always 409s trains reviewers to
 *     ignore errors.
 *   - Approve with unsaved edits in flight. Autosave is flushed first, or the
 *     published article is a stale copy of what the reviewer read.
 *   - Collapse a 409 into a generic failure. The detail names which citation
 *     broke, and that is the whole difference between an actionable error and
 *     a scavenger hunt.
 *
 * The layout is the page scrolling with the evidence column pinned, rather than
 * two independently scrolling panes. Side by side is the requirement - the
 * reviewer cross-checks one against the other continuously, and a tabbed layout
 * turns every check into a context switch - but a pinned column gets that
 * without trapping the wheel in whichever pane the cursor happens to be over.
 *
 * The decision controls sit at the bottom of that column, under the evidence
 * they follow from. Putting Approve in the top bar, which is the reflex, places
 * it where a reviewer's hand rests *before* they have read anything.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useParams } from "react-router-dom";

import {
  approveArticle,
  consoleKeys,
  fetchArticleDetail,
  fetchCardPreview,
  rejectArticle,
  saveContent,
  saveCorrection,
} from "@/lib/api/console";
import { VerdictMark } from "@/features/evidence/VerdictMark";
import { VERDICT_LABELS } from "@/features/evidence/labels";
import { readingTimeLabel } from "@/lib/readingTime";
import { ArticleEditor } from "./editor/ArticleEditor";
import { describeError } from "./errors";
import { FeedPreview } from "./FeedPreview";
import { MetaEditor } from "./MetaEditor";
import { PublishedDecision } from "./PublishedDecision";
import { SubjectPicker } from "./SubjectPicker";
import { SourcesPanel, ValidationSummary } from "./SourcesPanel";
import { WhyItFailed } from "./WhyItFailed";
import { SECTION_LABEL } from "./controls";
import {
  ACTION_ERROR_ALERT,
  APPROVE_BUTTON,
  BACK_TO_QUEUE,
  DECISION_BLOCK,
  DECISION_NOTE,
  DRAFT_HEADLINE,
  DRAFT_META,
  DRAFT_STATUS_ROW,
  DRAFT_VERDICT_WORDING,
  EDITOR_SLOT,
  REASON_MISSING_ALERT,
  REJECT_BUTTON,
  REJECT_REASON_FIELD,
  REVIEW_BODY_COLUMN,
  REVIEW_COLUMNS,
  REVIEW_PAGE,
  REVIEW_SIDEBAR,
  REVIEW_TOP_BAR,
  RETRACTION_ALERT,
  SIDEBAR_SOURCES,
  STATUS_DIVIDER,
  TILE_PICTURE,
  TOP_BAR_ACTION,
} from "./styles";
import { ROUTE_ERROR_MESSAGE, ROUTE_MESSAGE } from "@/features/shell/styles";
import { useAutosave } from "./useAutosave";
import { useIllustration } from "./useIllustration";

export function ReviewDetail() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const [actionError, setActionError] = useState<string | null>(null);
  const [focusedHandle, setFocusedHandle] = useState<string | null>(null);
  const [rejectReason, setRejectReason] = useState("");
  const [reasonMissing, setReasonMissing] = useState(false);
  const [previewOpen, setPreviewOpen] = useState(false);
  const [sideTab, setSideTab] = useState<"evidence" | "why">("evidence");
  const previewTrigger = useRef<HTMLElement | null>(null);

  /**
   * Preview exactly what the reviewer is looking at.
   *
   * The flush is the same one `approve` does, for the same reason: the server
   * derives the tile from `edited_content`, so an unflushed edit would be
   * previewed as though it had not been made. Its result is deliberately not
   * checked, unlike in `goBack` - leaving loses work, previewing loses nothing,
   * and a failed save already blocks Approve and says so in the editor.
   */
  async function openPreview() {
    previewTrigger.current = document.activeElement as HTMLElement | null;
    await autosave.flush();
    void queryClient.invalidateQueries({ queryKey: consoleKeys.card(id) });
    setPreviewOpen(true);
  }

  function closePreview() {
    setPreviewOpen(false);
    // Back to the button that opened it, or the reviewer's place on the page
    // is wherever the browser decides after the dialog leaves the tree.
    previewTrigger.current?.focus();
  }

  const { data: article, status } = useQuery({
    queryKey: consoleKeys.article(id),
    queryFn: () => fetchArticleDetail(id),
    enabled: Boolean(id),
  });
  // A published article is edited as a correction: typed into its own draft,
  // which readers do not see until it is published with a note.
  const correcting = article?.status === "published";
  // The editor loads `editedContent ?? originalContent`; only edited content is
  // what a save must start from (null for an unedited draft).
  const autosave = useAutosave(
    id,
    article
      ? ((correcting ? article.correctionDraft : article.editedContent) ?? null)
      : undefined,
    correcting ? saveCorrection : saveContent,
  );

  // Part of drawing: until the tile beside Publish shows the new picture, Publish
  // waits, or one nobody has seen could go live.
  const { flush } = autosave;
  const showNewTile = useCallback(async () => {
    await flush();
    await queryClient.refetchQueries({ queryKey: consoleKeys.card(id) });
  }, [flush, id, queryClient]);
  const illustration = useIllustration(id, showNewTile);
  const drawing = illustration.working !== null;

  // The tile has a picture of its own that the article does not show, so it is
  // put beside Publish: code cannot see text or a brand an image model drew.
  const tile = useQuery({
    queryKey: consoleKeys.card(id),
    queryFn: () => fetchCardPreview(id),
    enabled: article?.status === "pending_review",
  });
  useEffect(() => {
    if (autosave.state === "saved") {
      void queryClient.invalidateQueries({ queryKey: consoleKeys.card(id) });
    }
  }, [autosave.state, id, queryClient]);

  const approve = useMutation({
    mutationFn: async () => {
      // Publish exactly what the reviewer is looking at. An edit that did not
      // save (a conflict found by this very flush) must stop the publish, or the
      // server's version, which this reviewer never saw, goes live.
      if (!(await autosave.flush())) {
        throw new Error("Your edits are not saved. Resolve that before publishing.");
      }
      await approveArticle(id);
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["console"] });
      void navigate("/review");
    },
    onError: (error) => setActionError(describeError(error)),
  });

  const reject = useMutation({
    mutationFn: (reason: string) => rejectArticle(id, reason),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["console"] });
      void navigate("/review");
    },
    onError: (error) => setActionError(describeError(error)),
  });

  if (status === "pending") {
    return (
      <p className={ROUTE_MESSAGE}>Loading draft…</p>
    );
  }
  if (status === "error" || !article) {
    return (
      <p className={ROUTE_ERROR_MESSAGE}>Could not load this draft.</p>
    );
  }

  const canApprove = article.status === "pending_review";
  // Rejection is the only way a draft leaves the queue - there is no delete,
  // so it has to be reachable from validation_failed too, or those drafts have
  // no available action at all. They remain unapprovable.
  const canDiscard = canApprove || article.status === "validation_failed";
  const blockedByUnsaved = autosave.state === "error" || autosave.state === "conflict";
  /**
   * A draft the search came up empty on is not publishable from here.
   *
   * `no_evidence` is a real verdict and the article is a well-formed one - it
   * takes the ordinary path and passes validation on its merits - so nothing
   * downstream refuses it. That is what makes the button the place to stop it:
   * the reviewer is the only one who can tell "we searched and the literature
   * is silent" from "this query never had a chance", and the second is by far
   * the more common way a run ends with an empty source list. Reject is still
   * available, and the reason it takes is what the query gets fixed from.
   */
  const foundNothing =
    article.verdict === "no_evidence" || article.sources.length === 0;
  const restsOnWeakEvidence = article.sources.some((s) => s.wasCited && s.isWeakEvidence);
  const body =
    (correcting ? article.correctionDraft : null) ??
    article.editedContent ??
    article.originalContent;
  // Handles, not rows: `sources` holds one row per paper per claim.
  const retracted = [
    ...new Set(
      article.sources.filter((s) => s.wasCited && s.retracted).map((s) => s.citationHandle),
    ),
  ];

  /**
   * Leaving flushes first. Unmount flushes too, but that fires after the route
   * has already changed - if the save then fails there is no screen left to
   * report it on, and the reviewer walks away believing an edit was kept.
   */
  async function goBack() {
    // The server draws the picture and this page puts it in the article.
    if (
      drawing &&
      !window.confirm("A picture is still being drawn. Leave anyway and lose it?")
    ) {
      return;
    }
    const saved = await autosave.flush();
    if (!saved) {
      const leave = window.confirm(
        "Some edits could not be saved. Leave anyway and lose them?",
      );
      if (!leave) return;
    }
    void navigate("/review");
  }

  function onReject() {
    setActionError(null);
    if (!rejectReason.trim()) {
      // Not a server rule - the reason is the single most useful artefact a
      // discarded draft leaves behind, because it is what the synthesis prompt
      // gets fixed from. Blocking here is cheaper than losing it.
      setReasonMissing(true);
      return;
    }
    setReasonMissing(false);
    reject.mutate(rejectReason.trim());
  }

  return (
    <main className={REVIEW_PAGE}>
      <div className={REVIEW_TOP_BAR}>
        <button onClick={() => void goBack()} className={BACK_TO_QUEUE}>
          ← Queue
        </button>
        {/* Identity and sign-out live in `ReviewHeader` now that the desk
            has its own chrome - two sign-out buttons on one screen is one
            more than a reviewer needs. */}
        <button
          onClick={() => void openPreview()}
          title="See the feed tile this draft would publish as"
          className={TOP_BAR_ACTION}
        >
          Show draft
        </button>
      </div>

      {previewOpen ? (
        <FeedPreview articleId={id} illustration={illustration} onClose={closePreview} />
      ) : null}

      <div className={REVIEW_COLUMNS}>
        <section className={REVIEW_BODY_COLUMN}>
          <div className={DRAFT_STATUS_ROW}>
            <span className={SECTION_LABEL}>
              {/* Matches the queue tab's wording - a reviewer arrives here by
                  clicking that tab, and two names for one state reads as two
                  states. See the note on `TABS` in ReviewQueue.tsx. */}
              {article.status === "validation_failed"
                ? "Draft · evidence too weak"
                : article.status === "pending_review"
                  ? "Draft · pending review"
                  : `Draft · ${article.status.replace(/_/g, " ")}`}
            </span>
            <span aria-hidden className={STATUS_DIVIDER} />
            <VerdictMark verdict={article.verdict} />
            <span className={DRAFT_VERDICT_WORDING}>
              {VERDICT_LABELS[article.verdict]}
            </span>
            {article.verdictQualifier ? (
              <span className={DRAFT_META}>{article.verdictQualifier}</span>
            ) : null}
            {/* The reader is shown this number on the published page; the
                reviewer deciding whether the draft is finished should see the
                same one, from the same function. */}
            <span className={DRAFT_META}>
              {readingTimeLabel(body)}
            </span>
            <span className={DRAFT_META}>{article.topic}</span>
          </div>

          {retracted.length > 0 || article.retractionFlaggedAt ? (
            <p role="alert" className={RETRACTION_ALERT}>
              {retracted.length > 0
                ? `Retracted since it was cited: ${retracted.join(", ")}. `
                : "A cited source was retracted after this article was written. "}
              Check whether the conclusion still holds without it.
            </p>
          ) : null}
          {article.status === "withdrawn" ? (
            <p role="note" className={RETRACTION_ALERT}>
              Withdrawn
              {article.withdrawnAt
                ? ` ${new Date(article.withdrawnAt).toLocaleDateString()}`
                : ""}
              : {article.withdrawalReason}
            </p>
          ) : null}

          {/* Editable while the draft is pending (PATCH /meta). After that the
              headline is something a reader was shown, so it is read-only. */}
          {canApprove ? (
            <MetaEditor key={article.id} article={article} />
          ) : (
            <h1 className={DRAFT_HEADLINE}>{article.headline}</h1>
          )}

          <div className={EDITOR_SLOT}>
            <ArticleEditor
              content={body}
              autosave={autosave}
              illustration={illustration}
              picturesEditable={canApprove}
              onCitationClick={setFocusedHandle}
            />
          </div>
        </section>

        <aside className={REVIEW_SIDEBAR}>
          <div role="tablist" className="mb-3 flex gap-4">
            {(["evidence", "why"] as const).map((t) => (
              <button
                key={t}
                role="tab"
                aria-selected={sideTab === t}
                onClick={() => setSideTab(t)}
                className={`${SECTION_LABEL} ${sideTab === t ? "underline" : "opacity-60"}`}
              >
                {t === "evidence" ? "Evidence" : "Need to be checked"}
              </button>
            ))}
          </div>

          {/* Both stay mounted and one is hidden, so the reviewer's "fixed"
              ticks survive a trip to the other tab. */}
          <div hidden={sideTab !== "why"}>
            <WhyItFailed
              report={article.validationReport}
              sources={article.sources}
              verdict={article.verdict}
              doc={body}
            />
          </div>
          <div hidden={sideTab !== "evidence"}>
            <ValidationSummary
              report={article.validationReport}
              grade={article.evidenceGrade}
              verdict={article.verdict}
              restsOnWeakEvidence={restsOnWeakEvidence}
            />

            <div className={SIDEBAR_SOURCES}>
              <SourcesPanel sources={article.sources} focusedHandle={focusedHandle} />
            </div>
          </div>

          {/* Classification sits above the decision, not inside it: it is
              metadata a reviewer sets while reading, and it stays editable
              after publication. Grouping it with Approve would imply it is
              part of the irreversible act. */}
          <SubjectPicker articleId={article.id} subject={article.subject} />

          {correcting ? (
            <PublishedDecision article={article} autosave={autosave} />
          ) : (
          <div className={DECISION_BLOCK}>
            <span className={SECTION_LABEL}>Decision</span>

            {canApprove && tile.data?.image ? (
              <figure>
                <img
                  src={tile.data.image}
                  alt={tile.data.imageAlt || "The feed tile's picture"}
                  className={TILE_PICTURE}
                />
                <figcaption className={DECISION_NOTE}>
                  The picture on the feed tile. Check it for wrong text, brands or jewellery.
                </figcaption>
              </figure>
            ) : null}
            {canApprove && tile.isError ? (
              <p role="alert" className={ACTION_ERROR_ALERT}>
                Could not load the feed tile&apos;s picture. Check it with Show draft.
              </p>
            ) : null}

            <button
              onClick={() => {
                setActionError(null);
                if (
                  retracted.length > 0 &&
                  !window.confirm(
                    `${retracted.join(", ")} has been retracted. Publish anyway?`,
                  )
                ) {
                  return;
                }
                approve.mutate();
              }}
              disabled={
                !canApprove ||
                approve.isPending ||
                blockedByUnsaved ||
                foundNothing ||
                drawing
              }
              title={
                !canApprove
                  ? "Only drafts pending review can be published"
                  : foundNothing
                    ? "No evidence was found for this draft, so it cannot be published"
                    : blockedByUnsaved
                      ? "Unsaved edits: resolve the save error first"
                      : drawing
                        ? "A picture is still being drawn"
                        : "Publish this article to the public feed"
              }
              className={APPROVE_BUTTON}
            >
              {approve.isPending ? "Publishing…" : "Publish to the public feed"}
            </button>

            {/* Named, so the button is not an abstract state change. This is
                the only path to `published` in the system, and it puts the
                article in front of every reader - worth saying in words. */}
            <p className={DECISION_NOTE}>
              {foundNothing ? (
                <>
                  Retrieval returned no usable sources, so there is nothing here
                  for a reader to check. Reject it with a reason, because that reason is
                  what the query gets fixed from.
                </>
              ) : (
                <>
                  Publishing puts this on the public feed at <code>/a/{article.slug}</code>,
                  recorded against your name.
                </>
              )}
            </p>

            <input
              value={rejectReason}
              onChange={(event) => {
                setRejectReason(event.target.value);
                setReasonMissing(false);
              }}
              disabled={!canDiscard}
              aria-label={canApprove ? "Reason for rejecting" : "Reason for discarding"}
              placeholder={
                canApprove
                  ? "Reason for rejecting (required)"
                  : "Reason for discarding (required)"
              }
              className={REJECT_REASON_FIELD}
            />

            <button
              onClick={onReject}
              disabled={!canDiscard || reject.isPending}
              title={
                canDiscard
                  ? "Removes this draft from the queue. The reason is kept."
                  : "Already resolved"
              }
              className={REJECT_BUTTON}
            >
              {canApprove ? "Reject" : "Discard"}
            </button>

            {reasonMissing ? (
              <p role="alert" className={REASON_MISSING_ALERT}>
                A reason is required before a draft can be rejected.
              </p>
            ) : null}

            {actionError ? (
              <p role="alert" className={ACTION_ERROR_ALERT}>
                {actionError}
              </p>
            ) : null}

            <p className={DECISION_NOTE}>
              Approval writes your name, the timestamp and the edited copy. The
              model's original draft is kept unchanged.
            </p>
          </div>
          )}
        </aside>
      </div>
    </main>
  );
}
