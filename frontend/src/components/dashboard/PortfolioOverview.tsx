import React from "react";
import {
  accountTotals, AVERAGE_COST_FAILED, balanceLines, noPriceWords, unrealizedGain, type LivePrice,
} from "../../utils/dashboard";
import { formatBtc, formatSignedUsd, formatUsd } from "../../utils/format";
import BalanceLineRow from "./BalanceLineRow";
import FigureRow from "./FigureRow";
import { useOpenLines } from "./useOpenLines";

interface PortfolioOverviewProps {
  balances: AccountBalance[];
  averageCostBasis: number | null;
  /** The server didn't give the average cost: nothing to wait for */
  averageCostFailed?: boolean;
  price: LivePrice;
}

/** Current USD value of all BTC held at today's live price, or the same
 * loading/no-price words Unrealized Gains/Losses shows (#1196). */
function btcValue(price: LivePrice, totalBtc: number): string {
  if (price.loading) return "Loading...";
  if (price.value === null) return noPriceWords(price);
  return formatUsd(totalBtc * price.value);
}

/** What the BTC held would gain or lose if sold at today's price: the
 * accounts' own gains added up (#770), never the rounded average's. */
function unrealizedGains(price: LivePrice, balances: AccountBalance[]): React.ReactNode {
  // Without a price there is nothing to wait for: say why, as the price card does
  if (!price.loading && price.value === null) {
    return noPriceWords(price);
  }
  const gains = price.loading ? null : unrealizedGain(price.value, balances);
  if (gains === null) {
    return "Loading...";
  }
  const isGain = gains >= 0;
  return (
    <span className={isGain ? "text-gain" : "text-loss"}>
      {formatSignedUsd(gains)}
    </span>
  );
}

/** The average cost per BTC, or why it isn't there: a failed request says
 * so, since "Loading..." would never end. */
function averageCost(averageCostBasis: number | null, failed: boolean): string {
  if (averageCostBasis !== null) return formatUsd(averageCostBasis);
  return failed ? AVERAGE_COST_FAILED : "Loading...";
}

/** Each kind's balance, with a caret listing its accounts where there's
 * something to list (#674: more than one, or a hidden one still holding
 * something; a bitcoin account's with its own cost and gain, #709), then
 * the BTC held in all of them, its current USD value (#1196), what it cost
 * on average and what it would gain. */
const PortfolioOverview: React.FC<PortfolioOverviewProps> = ({ balances, averageCostBasis, averageCostFailed = false, price }) => {
  const [open, toggle] = useOpenLines();
  const totals = accountTotals(balances);
  return (
    <div className="card portfolio-overview">
      <h3 className="card-title">Portfolio Overview</h3>

      {balanceLines(balances).map((line) => (
        <BalanceLineRow key={line.key} line={line} open={open.includes(line.key)} onToggle={() => toggle(line.key)}
          price={price.loading ? null : price.value} />
      ))}

      <hr />

      <FigureRow label="Total BTC">{formatBtc(totals.totalBtc)}</FigureRow>
      <FigureRow label="BTC Value (USD)">
        {btcValue(price, totals.totalBtc)}
      </FigureRow>
      <FigureRow label="Avg. Cost per BTC">
        {averageCost(averageCostBasis, averageCostFailed)}
      </FigureRow>
      <FigureRow label="Unrealized Gains/Losses">
        {unrealizedGains(price, balances)}
      </FigureRow>
    </div>
  );
};

export default PortfolioOverview;
