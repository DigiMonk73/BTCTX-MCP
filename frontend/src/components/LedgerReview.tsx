import React, { useCallback, useEffect, useRef, useState } from "react";
import api from "../api";
import { useConfirm } from "../contexts/useConfirm";
import { showTheList } from "../utils/reminderList";
import { reviewSummary } from "../utils/transactionList";
import HourlyCheck from "./ledgerReview/HourlyCheck";
import TransactionPanel from "./TransactionPanel";
import type { HourlyPick, LedgerReviewResponse, ReviewCheck } from "./ledgerReview/types";

interface HourlyResult {
  changed: { id: number }[];
  backup: string | null;
  recalculated: boolean;
}

/** Opens a row's transaction in the form (#1016): Transactions has no search to find "#178" by. */
type EditRow = (id: number) => void;

const ReviewItems: React.FC<{ check: ReviewCheck; onEdit: EditRow }> = ({ check, onEdit }) => (
  <ul aria-label={check.title}>
    {check.items.map((item) => (
      <li key={item.id}>
        {reviewSummary(item)} — {item.issue} {item.change}{" "}
        <button type="button" onClick={() => onEdit(item.id)} className="btn btn-quiet btn-sm">
          Edit
        </button>
      </li>
    ))}
  </ul>
);

/**
 * A reminder (#128): its rows aren't errors, so one explanation for
 * the group and the list folded until asked for. Nothing is saved: the
 * deposits' group shrinks as the owner edits them; the sales' (#349)
 * stays, since nothing would clear it.
 */
const ReminderGroup: React.FC<{ check: ReviewCheck; onEdit: EditRow }> = ({ check, onEdit }) => {
  const [open, setOpen] = useState(false);
  return (
    <div className="ledger-review-check">
      <strong>
        {check.title}: {check.count}
      </strong>
      {check.explanation.map((paragraph) => (
        <p key={paragraph} className="settings-option-subtitle">
          {paragraph}
        </p>
      ))}
      <p className="settings-option-subtitle">{check.action}</p>
      <button onClick={() => setOpen(!open)} className="btn btn-secondary">
        {open ? "Hide the list" : showTheList(check.key, check.count)}
      </button>
      {open && <ReviewItems check={check} onEdit={onEdit} />}
    </div>
  );
};

interface RowFormProps {
  /** Once a row's Edit was used: the form is on the page from then, open or closed */
  wanted: boolean;
  /** The transaction it shows, or null while closed */
  id: number | null;
  onClose: () => void;
  onSaved: () => void;
  returnFocus: React.RefObject<HTMLButtonElement | null>;
}

/** The Transactions page's form, for the row whose Edit was pressed. */
const RowForm: React.FC<RowFormProps> = ({ wanted, id, onClose, onSaved, returnFocus }) =>
  wanted ? (
    <TransactionPanel
      isOpen={id !== null}
      transactionId={id}
      onClose={onClose}
      onSubmitSuccess={onSaved}
      returnFocus={returnFocus}
    />
  ) : null;

/**
 * A save from a row's form asks the review again, and the row it was opened
 * from may be gone when the answer comes, the keyboard's focus with it. Once
 * the review is back (`busy` over), focus left on nothing goes to `target`.
 * Returns what to call at such a save.
 */
function useFocusKept(busy: boolean, target: React.RefObject<HTMLElement | null>): () => void {
  const wanted = useRef(false);
  useEffect(() => {
    if (busy || !wanted.current) return;
    wanted.current = false;
    if (document.activeElement === document.body) target.current?.focus();
  }, [busy, target]);
  return useCallback(() => {
    wanted.current = true;
  }, []);
}

interface LedgerReviewProps {
  /** Each answer, or null when the review failed: the section's summary (#355). A stable function. */
  onReview?: (review: LedgerReviewResponse | null) => void;
  /** Changed by Settings once another section saved what the review reads (the tax timezone, Recalculate
   * Ledger, an exchange's 1099-DA switch, #645): asked again. */
  round?: number;
}

/**
 * Settings section: the Ledger review (GET /api/review) — saved
 * transactions worth a second look after an upgrade. Looking changes
 * nothing; the owner edits a transaction or runs Recalculate Ledger
 * themselves, or applies the hourly check's values (#144).
 */
const LedgerReview: React.FC<LedgerReviewProps> = ({ onReview, round }) => {
  const askConfirm = useConfirm();
  const [review, setReview] = useState<LedgerReviewResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [editing, setEditing] = useState<number | null>(null);
  // The form (with its guard for unsaved changes) joins the page at a row's
  // first Edit and then stays, closed: closing it gives the focus back
  const [formWanted, setFormWanted] = useState(false);
  const edit = useCallback((id: number) => {
    setFormWanted(true);
    setEditing(id);
  }, []);
  // Where focus goes when the row a form was opened from is no longer there
  const checkAgain = useRef<HTMLButtonElement>(null);
  const keepFocus = useFocusKept(loading, checkAgain);

  // Asked again while an earlier review is still on its way (Settings' refresh,
  // Check again): only the last one asked for is shown, whichever comes last
  const asked = useRef(0);
  const load = useCallback(async () => {
    const ask = ++asked.current;
    setLoading(true);
    setFailed(false);
    try {
      const res = await api.get<LedgerReviewResponse>("/review");
      if (ask !== asked.current) return;
      setReview(res.data);
      onReview?.(res.data);
    } catch {
      if (ask !== asked.current) return;
      setFailed(true);
      onReview?.(null);
    } finally {
      if (ask === asked.current) setLoading(false);
    }
  }, [onReview]);

  useEffect(() => {
    void load();
  }, [load, round]);

  // Only the hourly check applies anything: it asks first (HourlyCheck)
  // Its outcome stays shown after the review reloads (load() clears `failed`)
  const applyHourly = async (pick: HourlyPick, question: string): Promise<boolean> => {
    if (
      !(await askConfirm({
        title: "Apply hourly prices?",
        message: question,
        confirmLabel: "Apply",
        wide: true,
      }))
    ) {
      return false;
    }
    setLoading(true);
    setNotice(null);
    let applied = false;
    try {
      const { data } = await api.post<HourlyResult>("/review/hourly-prices", pick);
      const n = data.changed.length;
      setNotice(!data.recalculated ? "Nothing changed: those values are already at that price." :
        `Changed ${n} transaction${n === 1 ? "" : "s"} and recalculated the ledger` +
        (data.backup ? `; the copy from before is backups/${data.backup} in BitcoinTX's data folder.` : "."));
      applied = true;
    } catch {
      setNotice("The apply failed, or its answer didn't arrive: the review below shows the ledger as it is now.");
    } finally {
      setLoading(false);
    }
    await load();
    return applied;
  };

  const found = review?.checks.filter((c) => c.count > 0 && c.kind === "check") ?? [];
  const reminders = review?.checks.filter((c) => c.count > 0 && c.kind === "reminder") ?? [];

  return (
    <>
      <div className="settings-option">
        <div className="option-info">
          <span className="settings-option-title">Transactions to check</span>
          <p className="settings-option-subtitle">
            Saved transactions worth a second look after an upgrade. Looking changes nothing:
            only what you apply below does, after asking.
          </p>
        </div>
        <button ref={checkAgain} onClick={load} disabled={loading} className="btn btn-secondary">
          {loading ? "Checking..." : "Check again"}
        </button>
      </div>
      {failed && <p className="settings-option-subtitle">The review could not be loaded.</p>}
      {notice && <p className="settings-option-subtitle">{notice}</p>}
      {review?.recalc_error && (
        <p className="settings-option-subtitle">
          Recalculate Ledger would stop with: {review.recalc_error}
        </p>
      )}
      {review && review.total === 0 && (
        <p className="settings-option-subtitle">
          {review.reminders > 0 ? "Nothing looks wrong." : "Nothing to review."}
        </p>
      )}
      {found.map((check) =>
        check.key === "day_priced_values" ? (
          <HourlyCheck key={check.key} check={check} busy={loading} onApply={applyHourly} onEdit={edit} />
        ) : (
          <div key={check.key} className="ledger-review-check">
            <strong>
              {check.title}: {check.count}
            </strong>
            <ReviewItems check={check} onEdit={edit} />
            <p className="settings-option-subtitle">{check.action}</p>
          </div>
        ),
      )}
      {reminders.map((check) => (
        <ReminderGroup key={check.key} check={check} onEdit={edit} />
      ))}
      {review && review.total + review.reminders > 0 && (
        <p className="settings-option-subtitle">Dates in {review.timezone}.</p>
      )}
      <RowForm
        wanted={formWanted}
        id={editing}
        onClose={() => setEditing(null)}
        onSaved={() => {
          keepFocus();
          void load();  // what was saved may clear its row, or change another's
        }}
        returnFocus={checkAgain}
      />
    </>
  );
};

export default LedgerReview;
