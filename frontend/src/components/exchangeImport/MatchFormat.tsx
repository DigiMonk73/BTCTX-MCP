import React, { useMemo } from "react";
import { ZONE_IN_DATES, computersZone, fileZones, type Draft, type Question, type Reading } from "../../utils/exchangeMapping";

interface MatchFormatProps {
  draft: Draft;
  /** How the file is read so far: the owner's answers, and what the file says itself. */
  read: Reading;
  disabled: boolean;
  onChange: (patch: Partial<Draft>) => void;
}

type FeeAnswer = "buyAfterFee" | "sellAfterFee" | "sendFeeIncluded";

// Each fee question, asked outright with no answer picked (#1131): a fee counted twice or not at all moves a
// buy's cost, a sell's proceeds or the coins a send moved
const FEE_QUESTIONS: { question: Question; answer: FeeAnswer; asks: string; yes: string; no: string }[] = [
  { question: "buy", answer: "buyAfterFee", asks: "Does a buy's dollar amount already include its fee?",
    yes: "Yes, it's the total I paid", no: "No, the fee is on top" },
  { question: "sell", answer: "sellAfterFee", asks: "Does a sell's dollar amount already have its fee taken out?",
    yes: "Yes, it's what I received", no: "No, the fee still comes out" },
  { question: "send", answer: "sendFeeIncluded", asks: "Does a send's bitcoin amount include the network fee?",
    yes: "Yes", no: "No, the fee is on top" },
];

const zoneLabel = (zone: string) =>
  zone === ZONE_IN_DATES ? "Each date says its own zone"
    : zone === computersZone() && zone !== "UTC" ? `${zone} (this computer's zone)` : zone;

/** One of two ways as a select holds it, `second` for true; "" for no answer yet. */
const choice = (answer: boolean | null, first: string, second: string) => (answer === null ? "" : answer ? second : first);
const answered = (value: string, second: string) => (value === "" ? null : value === second);

/** How the file writes its times, dollars and numbers: asked, never assumed. */
const MatchFormat: React.FC<MatchFormatProps> = ({ draft, read, disabled, onChange }) => {
  const zones = useMemo(() => fileZones(draft.zone), [draft.zone]);
  return (
    <fieldset className="match-group">
      <legend>How the file writes things</legend>
      <div className="match-grid">
        <div className="field">
          <label htmlFor="match-zone">What time zone are the file&apos;s times in?</label>
          <select id="match-zone" className="input" value={read.zone} disabled={disabled}
            aria-describedby={read.zoneFromColumn ? "match-zone-set match-zone-hint" : "match-zone-hint"}
            onChange={(e) => onChange({ zone: e.target.value })}>
            <option value="">Choose…</option>
            {zones.map((z) => <option key={z} value={z}>{zoneLabel(z)}</option>)}
          </select>
          {read.zoneFromColumn && <p id="match-zone-set" className="field-hint">Set from the column name</p>}
          <p id="match-zone-hint" className="field-hint">
            {"Most exchanges use UTC. A column named like 'Date (UTC)' says so, and a date that shows its own zone "
              + "is read in it."}
          </p>
        </div>
        {read.asked.includes("numbers") && (
          <div className="field">
            <label htmlFor="match-numbers">Numbers are written</label>
            <select id="match-numbers" className="input" value={choice(read.decimalComma, "point", "comma")}
              disabled={disabled} onChange={(e) => onChange({ decimalComma: answered(e.target.value, "comma") })}>
              <option value="">Choose…</option>
              <option value="point">1,234.56</option>
              <option value="comma">1.234,56</option>
            </select>
          </div>
        )}
        {read.asked.includes("dates") && (
          <div className="field">
            <label htmlFor="match-dates">Dates are written</label>
            <select id="match-dates" className="input" value={choice(read.dayFirst, "month", "day")}
              disabled={disabled} onChange={(e) => onChange({ dayFirst: answered(e.target.value, "day") })}>
              <option value="">Choose…</option>
              <option value="month">Month first (04/01/2025 is April 1)</option>
              <option value="day">Day first (04/01/2025 is 4 January)</option>
            </select>
          </div>
        )}
      </div>
      {FEE_QUESTIONS.filter(({ question }) => read.asked.includes(question)).map(({ answer, asks, yes, no }) => (
        <fieldset key={answer} className="match-question">
          <legend className="field-label">{asks}</legend>
          <div className="match-words">
            {([[yes, true], [no, false]] as const).map(([label, value]) => (
              <label key={label} className="match-word">
                <input type="radio" name={`match-${answer}`} checked={draft[answer] === value} disabled={disabled}
                  onChange={() => onChange({ [answer]: value })} />
                {label}
              </label>
            ))}
          </div>
        </fieldset>
      ))}
    </fieldset>
  );
};

export default MatchFormat;
