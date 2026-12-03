// What Reports says for a year whose IRS forms this version of BitcoinTX
// doesn't have as final ones: none at all (#1110), or the IRS's drafts
// (#1114). The forms' download refuses a year without forms in the same
// words (backend/routers/reports.py, no_forms), and the screen shows a
// refusal as it is, so the two change together.
//
// A year that is over and newer than BitcoinTX's final forms is never told
// to "update" alone: after 1 January the newest BitcoinTX may itself have
// no final forms yet (the IRS late, or the update not out). Its drafts stay
// offered until BitcoinTX has the final ones (the owner, 2026-12-03), and
// from then on the screen says they are still drafts.

const OTHERS = "The Complete Tax Report and Transaction History work for any year.";

/** GET /reports/years, as far as these words need it. */
export interface FormYears {
  ledger_years: number[]; // newest first: the first is the tax year now
  form_years: number[] | null;
}

/** Whether `year` is older than the forms BitcoinTX has: none will come. */
function beforeTheForms(year: number, years: FormYears): boolean {
  return year <= Math.max(0, ...(years.form_years ?? []));
}

/** Whether `year` is over and newer than every year with forms: a newer BitcoinTX brings its forms. */
function awaitsANewerOne(year: number, years: FormYears): boolean {
  return !beforeTheForms(year, years) && isOver(year, years);
}

/** Whether `year` is over: the tax year now is a later one. */
function isOver(year: number, years: FormYears): boolean {
  return year < years.ledger_years[0];
}

/** The note for `year`, which has no forms. */
export function noFormsNote(year: number, years: FormYears): string {
  if (beforeTheForms(year, years)) return `BitcoinTX has no IRS forms for ${year}. ${OTHERS}`;
  if (awaitsANewerOne(year, years)) {
    return (
      `BitcoinTX has no IRS forms for ${year} yet. A newer BitcoinTX brings the final ones once the IRS has ` +
      `published them (usually in December or January): update when one is offered. ${OTHERS}`
    );
  }
  return (
    `BitcoinTX has no IRS forms for ${year} yet. The IRS publishes them around the end of that year (usually in ` +
    `December or January), and a newer BitcoinTX brings them then. ${OTHERS}`
  );
}

/** The same, short, after the year in the list, where such a year can't be chosen. */
export function noFormsLabel(year: number, years: FormYears): string {
  if (beforeTheForms(year, years)) return " (no IRS forms)";
  return awaitsANewerOne(year, years) ? " (IRS forms come in a newer BitcoinTX)" : " (no IRS forms yet)";
}

/** The note for `year`, whose forms are the IRS's drafts: a preview during the year, still drafts after it. */
export function draftNote(year: number, years: FormYears): string {
  if (isOver(year, years)) {
    return (
      `These are still the IRS's draft ${year} forms, marked DRAFT — DO NOT FILE on every page: BitcoinTX has no ` +
      `final ones yet. Don't file them. A newer BitcoinTX brings the final ones once the IRS has published them ` +
      `(usually in December or January): update when one is offered.`
    );
  }
  return (
    `Preview: these are the IRS's draft ${year} forms, marked DRAFT — DO NOT FILE on every page. Don't file them: ` +
    `a newer BitcoinTX brings the final ones once the IRS has published them (usually in December or January).`
  );
}

/** The same, short, after the year in the list. */
export function draftLabel(year: number, years: FormYears): string {
  return isOver(year, years) ? " – still the IRS's draft (not for filing)" : " – IRS draft (preview, not for filing)";
}
