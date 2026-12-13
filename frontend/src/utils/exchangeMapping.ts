// Matching another exchange's columns (B5b, #567): the owner's own mapping
// as the column matcher edits it, and the mapping it sends. A mapping says
// how to read a file, never where its rows go: the exchange and the wallet
// are chosen for each file.

/** The exchange file chosen when the owner matches another exchange's columns. */
export const MATCH_COLUMNS = "match";

export type Role = "date" | "time" | "kind" | "btc" | "usd" | "fee" | "fee_currency" | "fee_btc" | "asset"
  | "status" | "row_id";

export interface RoleInfo {
  role: Role;
  label: string;
  hint: string;
  required: boolean;
}

/** Each column the matcher asks for, in the order it shows them. */
export const ROLES: RoleInfo[] = [
  { role: "date", label: "Date", hint: "When it happened, with its time.", required: true },
  { role: "time", label: "Time", hint: "Only if the time is in a column of its own.", required: false },
  { role: "kind", label: "Kind of row", hint: "Buy, sell, send…: you say what each word means below.", required: true },
  { role: "btc", label: "Bitcoin amount", hint: "The bitcoin bought, sold, sent or received.", required: true },
  { role: "usd", label: "Dollar amount", hint: "What a buy cost or a sell brought.", required: false },
  { role: "fee", label: "Fee", hint: "In dollars, unless its cell (0.0001 BTC) or a column says its currency.", required: false },
  { role: "fee_currency", label: "Fee currency", hint: "Only if a column says each fee's currency (USD, BTC).", required: false },
  { role: "fee_btc", label: "Network fee in bitcoin", hint: "A send's fee, if it has a column of its own.", required: false },
  { role: "asset", label: "Asset", hint: "Only if the file has other coins: their rows are left out.", required: false },
  { role: "status", label: "Status", hint: "Only if some rows didn't complete: they're left out.", required: false },
  { role: "row_id", label: "Row id", hint: "The exchange's own id: a row repeated in the file is left out.", required: false },
];

/** What each kind means, as the matcher's choices say it. */
export const KIND_CHOICES: { kind: MappingKind; label: string }[] = [
  { kind: "buy", label: "Buy" },
  { kind: "sell", label: "Sell" },
  { kind: "send", label: "Send out" },
  { kind: "receive", label: "Receive in" },
  { kind: "income", label: "Income" },
  { kind: "interest", label: "Interest" },
  { kind: "reward", label: "Reward (staking, mining, bonus)" },
  { kind: "rebate", label: "Rebate (cash-back)" },
  { kind: "leave out", label: "Leave out" },
];

/** What the matcher asks about how the file writes things, beyond its columns (#1131). */
export type Question = "buy" | "sell" | "send" | "zone" | "numbers" | "dates";
type FeeKind = "buy" | "sell" | "send";

/** The matcher's state: a mapping being made or edited. How the file writes
 * a thing is the owner's answer, none until they give it ("" for the zone,
 * null for the others): a wrong zone, fee or format moves a figure, so none
 * is assumed (#1131). */
export interface Draft {
  /** A mapping the owner saved, being used or edited. */
  saved: boolean;
  /** Whether the saved mapping already holds an answer for numbers or dates:
   * true keeps the stored answer shown and fixed; false (saved as null, #1142)
   * lets a later file's cells settle it or ask the owner once it depends on it. */
  savedNumbers: boolean;
  savedDates: boolean;
  name: string;
  columns: Partial<Record<Role, string>>;
  kinds: Record<string, MappingKind | "">;
  zone: string;
  buyAfterFee: boolean | null;
  sellAfterFee: boolean | null;
  sendFeeIncluded: boolean | null;
  decimalComma: boolean | null;
  dayFirst: boolean | null;
  btcAssets: string[];
  done: string[];
}

export function emptyDraft(): Draft {
  return {
    saved: false, savedNumbers: false, savedDates: false, name: "", columns: {}, kinds: {}, zone: "",
    buyAfterFee: null, sellAfterFee: null, sendFeeIncluded: null, decimalComma: null, dayFirst: null,
    btcAssets: ["BTC"], done: [],
  };
}

/** How each question is named where the matcher lists what's left. */
const QUESTION_LABELS: Record<Question, string> = {
  buy: "A buy's fee", sell: "A sell's fee", send: "A send's network fee", zone: "Time zone",
  numbers: "How numbers are written", dates: "How dates are written",
};

// The columns whose cells are numbers
const NUMBER_ROLES: Role[] = ["btc", "usd", "fee", "fee_btc"];
// The only words a date's or a time's column may have beside "UTC" for its name to say the zone
const PLAIN_TIME_WORDS = new Set(["date", "time", "datetime", "timestamp", "created", "completed", "executed", "at", "and", "&"]);

/** A column name's words, "(UTC)" and "[UTC]" as the word itself. */
const nameWords = (name: string) => name.toLowerCase().replace(/[([]utc[)\]]/g, " utc ").split(/[\s_]+/).filter(Boolean);

/** Whether the columns the times are read from are named for UTC: "Date
 * (UTC)", "timestamp_utc", "Date" beside "Time (UTC)". The strictest rule
 * that knows those: each name is plain words for a date or a time, with
 * "UTC" once in one of them at least. Any other word, digit, sign or
 * punctuation ("UTC+2", "UTC−5", "non-UTC", "UTC offset", "Time (EST)") and
 * the zone is asked: a name that does say UTC another way costs one answer. */
export function namedForUtc(names: (string | null | undefined)[]): boolean {
  const words = names.filter((name): name is string => Boolean(name)).map(nameWords);
  const plain = words.every((name) => name.every((word) => word === "utc" || PLAIN_TIME_WORDS.has(word))
    && name.filter((word) => word === "utc").length <= 1);
  return plain && words.some((name) => name.includes("utc"));
}

/** Whether a kind's fee question applies: a word is read as that kind, and
 * a column is matched that its fee is read from (a buy's or a sell's from
 * the fee column, in dollars; a send's from it or the network fee's own).
 * Without one, no fee is read and the answer changes nothing. */
function feeAsked(columns: Partial<Record<Role, string | null>>, kinds: Record<string, MappingKind | "">, kind: FeeKind) {
  const column = kind === "send" ? columns.fee || columns.fee_btc : columns.fee;
  return Boolean(column) && Object.values(kinds).includes(kind);
}

/** What the file's cells say of a format (the columns route's verdicts):
 * `second` when every verdict is it, the first when none is, null when
 * they leave it unclear, undefined when no cell depends on it. */
function said(verdicts: (string | undefined)[], second: string): boolean | null | undefined {
  const given = verdicts.filter(Boolean);
  if (given.length === 0) return undefined;
  if (given.includes("unclear")) return null;
  const seconds = given.filter((v) => v === second).length;
  return seconds === given.length ? true : seconds === 0 ? false : null;
}

/** How the file is read, as far as it's known: each answer the owner gave,
 * or what the file says itself (its numbers and dates where its cells
 * settle them, UTC where the date's column is named for it); `asked` lists
 * the questions that apply, and an answer still "" or null is one to give.
 * A saved mapping's stored number or date answer stays shown and fixed (a
 * file's cells never take its place); one saved as null (#1142) isn't set
 * yet, so a later file's cells settle it or ask when they leave it unclear. */
export interface Reading {
  asked: Question[];
  zone: string;
  /** The zone is the column name's, not yet the owner's own answer. */
  zoneFromColumn: boolean;
  buyAfterFee: boolean | null;
  sellAfterFee: boolean | null;
  sendFeeIncluded: boolean | null;
  decimalComma: boolean | null;
  dayFirst: boolean | null;
}

export function reading(draft: Draft, file: FileColumnsResponse): Reading {
  const { columns, kinds } = draft;
  const fee = (kind: FeeKind, answer: boolean | null) => (feeAsked(columns, kinds, kind) ? answer : false);
  const numbers = draft.savedNumbers ? null : said(NUMBER_ROLES.map((role) => file.numbers?.[columns[role] ?? ""]), "comma");
  const dates = draft.savedDates ? null : said([file.date_orders?.[columns.date ?? ""]], "day");
  const zoneFromColumn = !draft.zone && namedForUtc([columns.date, columns.time]);
  const asked: Question[] = [
    ...(["buy", "sell", "send"] as const).filter((kind) => feeAsked(columns, kinds, kind)),
    "zone", ...(numbers === null ? ["numbers" as const] : []), ...(dates === null ? ["dates" as const] : []),
  ];
  return {
    asked,
    zone: zoneFromColumn ? "UTC" : draft.zone,
    zoneFromColumn,
    buyAfterFee: fee("buy", draft.buyAfterFee),
    sellAfterFee: fee("sell", draft.sellAfterFee),
    sendFeeIncluded: fee("send", draft.sendFeeIncluded),
    decimalComma: format(numbers, draft.decimalComma),
    dayFirst: format(dates, draft.dayFirst),
  };
}

/** A format as the file is read: what its cells settle; the owner's answer
 * where they leave it unclear, or for a saved answer (null until given);
 * and null where no cell depends on it (#1142), so nothing nobody said is
 * saved or kept hidden from an earlier file. */
function format(cells: boolean | null | undefined, answer: boolean | null): boolean | null {
  return cells === undefined ? null : (cells ?? answer);
}

/** The questions that apply and have no answer yet. */
function unanswered(read: Reading): Question[] {
  const answers: Record<Question, unknown> = {
    buy: read.buyAfterFee, sell: read.sellAfterFee, send: read.sendFeeIncluded, zone: read.zone || null,
    numbers: read.decimalComma, dates: read.dayFirst,
  };
  return read.asked.filter((question) => answers[question] === null);
}

// A column's usual names (lowercase), by the role they hold
const USUAL_NAMES: Record<Role, string[]> = {
  date: ["date", "timestamp", "datetime", "date (utc)", "time (utc)", "date & time (utc)", "created at"],
  time: [],
  kind: ["type", "transaction type", "kind", "event", "tag"],
  btc: ["btc", "amount btc", "btc amount", "amount (btc)", "quantity", "quantity transacted", "asset amount",
    "bitcoin amount", "unit count"],
  usd: ["usd", "amount usd", "usd amount", "amount (usd)", "subtotal"],
  fee: ["fee", "fees", "fee usd", "fee amount"],
  fee_currency: ["fee currency"],
  fee_btc: ["fee btc", "network fee btc"],
  asset: ["asset", "asset type", "coin"],
  status: ["status", "state"],
  row_id: ["id", "transaction id", "reference", "ref", "txid"],
};

/** The columns whose names say what they hold: a guess the owner checks,
 * each column for one role at most. */
export function guessColumns(columns: string[]): Partial<Record<Role, string>> {
  const taken = new Set<string>();
  const found: Partial<Record<Role, string>> = {};
  for (const { role } of ROLES) {
    const column = columns.find((c) => !taken.has(c) && USUAL_NAMES[role].includes(c.trim().toLowerCase()));
    if (column !== undefined) {
      found[role] = column;
      taken.add(column);
    }
  }
  return found;
}

// The words that can mean only one thing; anything else (a deposit of
// dollars or of bitcoin?) is the owner's to say
const PLAIN_WORDS: Record<string, MappingKind> = {
  buy: "buy", bought: "buy", purchase: "buy", purchased: "buy", sell: "sell", sold: "sell", sale: "sell",
};

export function guessKinds(words: string[]): Record<string, MappingKind> {
  let found: Record<string, MappingKind> = {};
  for (const word of words) {
    const kind = PLAIN_WORDS[word.trim().toLowerCase()];
    if (kind && !kindOf(found, word)) found = withKind(found, word, kind);
  }
  return found;
}

// The import reads a kind word in any case ("Buy" is "BUY"), so the matcher
// does too: one kind for every form of a word

/** The kind a word has, under any of its forms. */
export function kindOf(kinds: Record<string, MappingKind | "">, word: string): MappingKind | "" {
  const key = Object.keys(kinds).find((k) => k.trim().toLowerCase() === word.trim().toLowerCase());
  return key === undefined ? "" : kinds[key];
}

/** The kinds with `word`'s set to `kind` for every form of it ("": none, its rows left out). */
export function withKind<K extends string>(kinds: Record<string, K>, word: string, kind: K | ""): Record<string, K> {
  const others = Object.entries(kinds).filter(([k]) => k.trim().toLowerCase() !== word.trim().toLowerCase());
  return Object.fromEntries(kind ? [...others, [word, kind]] : others) as Record<string, K>;
}

/** The mapping the draft says for `file`: the columns chosen, the words
 * given a kind, and how the file is read (`reading`). A question not yet
 * answered goes as no zone and no fee in the amounts: `stillToAnswer`
 * keeps such a draft from a preview or a save. */
export function mappingFrom(draft: Draft, file: FileColumnsResponse): OwnMapping {
  const columns = Object.fromEntries(Object.entries(draft.columns).filter(([, name]) => name)) as unknown as OwnColumns;
  const kinds = Object.fromEntries(Object.entries(draft.kinds).filter(([, kind]) => kind)) as Record<string, MappingKind>;
  const read = reading(draft, file);
  const afterFee: ("buy" | "sell")[] = [];
  if (read.buyAfterFee) afterFee.push("buy");
  if (read.sellAfterFee) afterFee.push("sell");
  return {
    name: draft.name.trim(),
    columns,
    kinds,
    zone: read.zone,
    dollars_after_fee: afterFee,
    send_fee_included: read.sendFeeIncluded === true,
    decimal_comma: read.decimalComma,
    day_first: read.dayFirst,
    btc_assets: draft.btcAssets,
    done: draft.done,
  };
}

/** A saved mapping, to use or edit: each stored answer is kept fixed,
 * while a number or date format saved as null (#1142) wasn't set yet and
 * lets a later file settle or ask it. A fee question that didn't apply to
 * it as saved (no fee column, no word of that kind) was never asked, so it
 * has no answer: an edit that makes it apply asks. */
export function draftFrom(mapping: OwnMapping): Draft {
  const fee = (kind: FeeKind, answer: boolean) => (feeAsked(mapping.columns, mapping.kinds, kind) ? answer : null);
  return {
    saved: true,
    savedNumbers: mapping.decimal_comma !== null,
    savedDates: mapping.day_first !== null,
    name: mapping.name,
    columns: { ...mapping.columns },
    kinds: { ...mapping.kinds },
    zone: mapping.zone,
    buyAfterFee: fee("buy", mapping.dollars_after_fee.includes("buy")),
    sellAfterFee: fee("sell", mapping.dollars_after_fee.includes("sell")),
    sendFeeIncluded: fee("send", mapping.send_fee_included),
    decimalComma: mapping.decimal_comma,
    dayFirst: mapping.day_first,
    btcAssets: [...mapping.btc_assets],
    done: [...mapping.done],
  };
}

/** The matcher's question about a Status column, and how "Still to answer" names it. */
export const STATUS_QUESTION = "A completed row's status";
/** What the matcher says under it. Nothing ticked is no answer: every row
 * would be read, a pending or failed purchase as a buy (#1145). */
export const STATUS_HINT = "Tick each status that means a row completed: the rows of any other status are left out. "
  + "If every row counts, match no Status column.";

/** Whether the Status column matched still has no completed status: asked
 * of a saved mapping too, one saved before the question was. */
const statusUnanswered = (draft: Draft) => Boolean(draft.columns.status) && draft.done.length === 0;

/** The id of the matcher's "Still to answer" line: why Preview can't be clicked. */
export const STILL_TO_ANSWER_ID = "match-still-to-answer";

/** What the draft still needs before it can read `file`, each by its
 * label: the columns required, then a word read as a kind, then a Status
 * column's completed status, then each question about how the file writes
 * things that has no answer. */
export function stillToAnswer(draft: Draft, file: FileColumnsResponse): string[] {
  const missing = ROLES.filter((r) => r.required && !draft.columns[r.role]).map((r) => r.label);
  if (missing.length === 0 && !Object.values(draft.kinds).some(Boolean)) missing.push("What each kind of row is");
  if (statusUnanswered(draft)) missing.push(STATUS_QUESTION);
  return [...missing, ...unanswered(reading(draft, file)).map((question) => QUESTION_LABELS[question])];
}

/** "Each date says its own zone", among the zones a file's times can be in. */
export const ZONE_IN_DATES = "dates";

/** This computer's zone, as the browser names it. */
export const computersZone = () => Intl.DateTimeFormat().resolvedOptions().timeZone;

/** The zones a file's times can be in: UTC, this computer's, "each date
 * says its own", then every zone the browser knows (none on an older
 * Safari), and `chosen`, a saved mapping's, when the browser doesn't. */
export function fileZones(chosen = ""): string[] {
  const intl = Intl as unknown as { supportedValuesOf?: (key: string) => string[] };
  const all = intl.supportedValuesOf ? intl.supportedValuesOf("timeZone") : [];
  return Array.from(new Set(["UTC", computersZone(), ZONE_IN_DATES, ...all, ...(chosen ? [chosen] : [])]));
}
