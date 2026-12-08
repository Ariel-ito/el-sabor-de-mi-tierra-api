import { Prisma } from "@prisma/client";
import { Entry, OWNERS } from "./finance";
import { decimal, money, saleTotal, shippingOf } from "./math";

export type CashEntry = Entry & { date: Date };
const keys = [
  "collections",
  "purchases",
  "expenses",
  "distributions",
  "contributions",
  "advances",
  "repayments",
  "otherIncome",
  "otherExpenses",
] as const;
type Bucket = (typeof keys)[number];
type Event = {
  date: Date;
  bucket: Bucket;
  amount: Prisma.Decimal;
  cash: Prisma.Decimal;
  owed: Prisma.Decimal;
  owner: string | null;
  funding: boolean;
};

// A personal payment creates a liability, not a negative physical till.
// Repaying it reduces cash and that liability together: own balance stays put.
function events(entries: CashEntry[], asOf: Date): Event[] {
  const out: Event[] = [];
  for (const e of entries) {
    if (e.status !== "PAID" || e.date > asOf) continue;
    const amount = decimal(e.amount);
    const owner = e.paidBy !== "BUSINESS" ? e.paidBy : e.owner;
    const income = e.kind === "INCOME";
    const bucket: Bucket =
      e.systemKey === "OWNER_ADVANCE"
        ? "advances"
        : e.systemKey === "OWNER_REPAYMENT"
          ? "repayments"
          : e.systemKey === "OWNER_CONTRIBUTION"
            ? "contributions"
            : e.systemKey === "PROFIT_DISTRIBUTION"
              ? "distributions"
              : e.systemKey === "PRODUCT_PURCHASE"
                ? "purchases"
                : income
                  ? e.systemKey === "SALE" || e.systemKey === "TIPS"
                    ? "collections"
                    : "otherIncome"
                  : e.inResult
                    ? "expenses"
                    : "otherExpenses";
    const personal = !income && e.paidBy !== "BUSINESS";
    const owed =
      e.systemKey === "OWNER_ADVANCE"
        ? amount
        : e.systemKey === "OWNER_REPAYMENT"
          ? amount.neg()
          : personal && e.personalMode === "REIMBURSE"
            ? amount
            : decimal(0);
    out.push({
      date: e.date,
      bucket,
      amount: personal && e.personalMode === "CONTRIBUTE" ? decimal(0) : amount,
      cash: income ? amount : personal ? decimal(0) : amount.neg(),
      owed,
      owner,
      funding:
        e.systemKey === "OWNER_ADVANCE" || e.systemKey === "OWNER_REPAYMENT",
    });
    if (
      personal &&
      e.personalMode === "REIMBURSE" &&
      e.reimbursedAt &&
      e.reimbursedAt <= asOf
    ) {
      out.push({
        date: e.reimbursedAt,
        bucket: "repayments",
        amount,
        cash: amount.neg(),
        owed: amount.neg(),
        owner,
        funding: false,
      });
    }
  }
  return out.sort((a, b) => a.date.getTime() - b.date.getTime());
}

function sumEvents(rows: Event[]) {
  let cash = decimal(0),
    owed = decimal(0);
  const byOwner = Object.fromEntries(OWNERS.map((o) => [o.key, decimal(0)]));
  const advanceOwners = Object.fromEntries(
    OWNERS.map((o) => [o.key, decimal(0)]),
  );
  const totals = Object.fromEntries(keys.map((k) => [k, decimal(0)])) as Record<
    Bucket,
    Prisma.Decimal
  >;
  for (const e of rows) {
    cash = cash.add(e.cash);
    owed = owed.add(e.owed);
    if (e.owner && e.owner in byOwner)
      byOwner[e.owner] = byOwner[e.owner].add(e.owed);
    if (e.funding && e.owner && e.owner in advanceOwners)
      advanceOwners[e.owner] = advanceOwners[e.owner].add(e.owed);
    totals[e.bucket] = totals[e.bucket].add(e.amount);
  }
  return {
    ...(Object.fromEntries(keys.map((k) => [k, money(totals[k])])) as Record<
      Bucket,
      string
    >),
    cash: money(cash),
    owedToOwners: money(owed),
    ownBalance: money(cash.sub(owed)),
    owners: Object.fromEntries(
      Object.entries(byOwner).map(([k, v]) => [k, money(v)]),
    ),
    advanceOwners: Object.fromEntries(
      Object.entries(advanceOwners).map(([k, v]) => [k, money(v)]),
    ),
  };
}

export function cashPosition(entries: CashEntry[], asOf = new Date()) {
  return sumEvents(events(entries, asOf));
}

// Cuts follow the actual date of money movements, including collections from
// older orders. Windows are consecutive even if order cycles overlap.
export function cycleCashCuts(
  entries: CashEntry[],
  rounds: { id: string; name: string; opensAt: Date; closesAt: Date }[],
  asOf = new Date(),
) {
  const ordered = [...rounds].sort(
    (a, b) =>
      a.closesAt.getTime() - b.closesAt.getTime() || a.id.localeCompare(b.id),
  );
  const rows = events(entries, asOf);
  const closed = ordered.filter((r) => r.closesAt <= asOf);
  const current = ordered.find((r) => r.opensAt <= asOf && r.closesAt > asOf);
  const boundaries = [
    ...closed.map((r) => ({
      id: r.id,
      name: r.name,
      at: r.closesAt,
      current: false,
    })),
    {
      id: current?.id ?? "current",
      name:
        current?.name ??
        (closed.length ? "Después del último corte" : "Movimientos actuales"),
      at: asOf,
      current: true,
    },
  ];
  let cursor = 0,
    opening = decimal(0),
    startsAt: Date | null = null;
  return boundaries
    .map((b) => {
      const period: Event[] = [];
      while (cursor < rows.length && rows[cursor].date <= b.at)
        period.push(rows[cursor++]);
      const flow = sumEvents(period);
      const closing = opening.add(flow.ownBalance);
      const cut = {
        id: b.id,
        name: b.name,
        startsAt,
        endsAt: b.at,
        current: b.current,
        openingBalance: money(opening),
        closingBalance: money(closing),
        movementCount: period.length,
        flow,
      };
      opening = closing;
      startsAt = b.at;
      return cut;
    })
    .filter(
      (c) => !c.current || c.movementCount > 0 || !!current || !closed.length,
    );
}

type SoldOrder = {
  cancelledAt?: Date | null;
  delivery?: string;
  shippingFee?: Prisma.Decimal.Value | null;
  items: {
    quantity: Prisma.Decimal.Value;
    unitPrice: Prisma.Decimal.Value;
    totalAmount?: Prisma.Decimal.Value | null;
    allocations: {
      delivered: Prisma.Decimal.Value;
      receiptItem?: { effectiveUnitCost: Prisma.Decimal.Value } | null;
    }[];
  }[];
};
type Withdrawal = {
  reason: string;
  quantity: Prisma.Decimal.Value;
  unitCost: Prisma.Decimal.Value;
  date: Date;
};

// Realized margin uses deliveries and their original lots. Unpaid deliveries
// still earn margin; purchased stock and undelivered encargos do not.
export function realizedEarnings(
  orders: SoldOrder[],
  entries: CashEntry[],
  withdrawals: Withdrawal[],
  asOf = new Date(),
) {
  let sales = decimal(0),
    cost = decimal(0),
    shipping = decimal(0),
    missingCostLines = 0;
  for (const order of orders) {
    if (order.cancelledAt) continue;
    let anyDelivered = false;
    for (const item of order.items) {
      const quantity = decimal(item.quantity);
      if (quantity.lte(0)) continue;
      let delivered = decimal(0),
        itemCost = decimal(0),
        missing = false;
      for (const a of item.allocations) {
        const q = decimal(a.delivered);
        if (q.lte(0)) continue;
        delivered = delivered.add(q);
        if (a.receiptItem)
          itemCost = itemCost.add(q.mul(a.receiptItem.effectiveUnitCost));
        else missing = true;
      }
      delivered = Prisma.Decimal.min(quantity, delivered);
      if (delivered.lte(0)) continue;
      anyDelivered = true;
      sales = sales.add(decimal(saleTotal(item)).mul(delivered).div(quantity));
      cost = cost.add(itemCost);
      if (missing) missingCostLines++;
    }
    if (anyDelivered) shipping = shipping.add(shippingOf(order));
  }
  let expenses = decimal(0),
    tips = decimal(0),
    otherIncome = decimal(0),
    distributed = decimal(0);
  for (const e of entries) {
    if (e.status !== "PAID" || e.date > asOf) continue;
    if (e.systemKey === "PROFIT_DISTRIBUTION")
      distributed = distributed.add(e.amount);
    if (!e.inResult) continue;
    if (e.kind === "EXPENSE" && e.systemKey !== "PRODUCT_PURCHASE")
      expenses = expenses.add(e.amount);
    if (e.kind === "INCOME" && e.systemKey === "TIPS")
      tips = tips.add(e.amount);
    else if (e.kind === "INCOME" && e.systemKey !== "SALE")
      otherIncome = otherIncome.add(e.amount);
  }
  const losses = { LOSS: decimal(0), SAMPLE: decimal(0), PERSONAL: decimal(0) };
  for (const w of withdrawals) {
    if (w.date > asOf || !(w.reason in losses)) continue;
    const key = w.reason as keyof typeof losses;
    losses[key] = losses[key].add(decimal(w.quantity).mul(w.unitCost));
  }
  const gross = sales.sub(cost);
  const net = gross
    .add(shipping)
    .add(tips)
    .add(otherIncome)
    .sub(expenses)
    .sub(losses.LOSS)
    .sub(losses.SAMPLE)
    .sub(losses.PERSONAL);
  return {
    sales: money(sales),
    costOfSales: money(cost),
    shipping: money(shipping),
    tips: money(tips),
    otherIncome: money(otherIncome),
    expenses: money(expenses),
    loss: money(losses.LOSS),
    sample: money(losses.SAMPLE),
    personal: money(losses.PERSONAL),
    gross: missingCostLines ? null : money(gross),
    net: missingCostLines ? null : money(net),
    distributed: money(distributed),
    retained: missingCostLines ? null : money(net.sub(distributed)),
    missingCostLines,
  };
}
