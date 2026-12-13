// Which exchange's file the import reads, and for another exchange's (or
// one of the owner's saved mappings) the column matcher (B5b, #567).

import React from "react";
import { useConfirm } from "../../contexts/useConfirm";
import { MATCH_COLUMNS, mappingFrom, stillToAnswer, type Draft } from "../../utils/exchangeMapping";
import type { ExchangeFile } from "../../utils/useExchangeFile";
import ColumnMatcher from "./ColumnMatcher";
import ExchangeFilePicker from "./ExchangeFilePicker";
import "../../styles/exchangeImport.css";

interface ExchangeFileChoiceProps {
  exchange: ExchangeFile;
  file: File | null;
  disabled: boolean;
  /** Another mapping was chosen: a preview made with the old one is out of date. */
  onMappingChanged: () => void;
}

/** How a draft reads the file, and what it has yet to be told: an answer taken back reads no file. */
const read = (draft: Draft, file: FileColumnsResponse) =>
  JSON.stringify([mappingFrom({ ...draft, name: "" }, file), stillToAnswer(draft, file)]);

/** Whether a draft reads the file another way than the one before: its name alone doesn't. */
const readsOtherwise = (before: Draft, after: Draft, file: FileColumnsResponse) => read(before, file) !== read(after, file);

const ExchangeFileChoice: React.FC<ExchangeFileChoiceProps> = ({ exchange, file, disabled, onMappingChanged }) => {
  const askConfirm = useConfirm();
  const choose = (id: string) => {
    onMappingChanged();
    void exchange.choose(id, file);
  };
  // A file matched by hand whose columns are a ready-made mapping's
  const looksLike = exchange.chosenId === MATCH_COLUMNS && exchange.columns?.looks_like
    ? exchange.mappings?.find((m) => m.id === exchange.columns?.looks_like) : undefined;
  const ownChosen = exchange.matching && exchange.chosenId !== MATCH_COLUMNS;
  const removeIt = async () => {
    if (
      await askConfirm({
        title: "Delete mapping?",
        message: `Delete your mapping “${exchange.chosen?.name ?? ""}”? Its files can still be matched again.`,
        confirmLabel: "Delete",
        danger: true,
      })
    ) {
      onMappingChanged();
      // And again once it's gone: a preview made while the delete was on its way read the file by the deleted mapping
      void exchange.remove().then(onMappingChanged);
    }
  };
  return (
    <div className="exchange-file-choice">
      <ExchangeFilePicker mappings={exchange.mappings} value={exchange.chosenId} disabled={disabled} onChange={choose} />
      {looksLike && (
        <p className="note" role="note">
          This looks like {looksLike.name}'s file.{" "}
          <button type="button" className="btn btn-secondary btn-sm" disabled={disabled}
            onClick={() => choose(looksLike.id)}>
            Read it as {looksLike.name}'s
          </button>
        </p>
      )}
      {/* A file no mapping reads: its refusal stands where its columns would be matched (#1130) */}
      {exchange.refused && <p id={exchange.refusedId} className="note note-error" role="alert">{exchange.refused}</p>}
      {exchange.matching && exchange.columns && !exchange.refused && (
        <ColumnMatcher file={exchange.columns} draft={exchange.draft} disabled={disabled} saving={exchange.saving}
          onChange={(draft) => {
            if (exchange.columns && readsOtherwise(exchange.draft, draft, exchange.columns)) onMappingChanged();
            exchange.setDraft(draft);
          }}
          onSave={() => void exchange.save()} />
      )}
      {ownChosen && (
        <button type="button" className="btn btn-danger btn-sm" disabled={disabled} onClick={removeIt}>
          Delete this mapping
        </button>
      )}
    </div>
  );
};

export default ExchangeFileChoice;
