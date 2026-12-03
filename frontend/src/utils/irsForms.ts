// What Reports says for a year this version of BitcoinTX has no IRS forms
// for (#1110). The forms' download refuses such a year in the same words
// (backend/routers/reports.py, no_forms), and the screen shows a refusal as
// it is, so the two change together.
//
// A year that is over and newer than BitcoinTX's forms is never told to
// "update" alone: after 1 January the newest BitcoinTX may itself have no
// final forms yet (the IRS late, or the update not out).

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
  return !beforeTheForms(year, years) && year < years.ledger_years[0];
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
