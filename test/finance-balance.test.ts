import test from "node:test";
import assert from "node:assert/strict";
import {
  CashEntry,
  cashPosition,
  cycleCashCuts,
  realizedEarnings,
} from "../src/finance-balance";
const at = (day: number) =>
  new Date(`2026-11-${String(day).padStart(2, "0")}T18:00:00Z`);
const entry = (e: Partial<CashEntry>): CashEntry => ({
  date: at(1),
  kind: "EXPENSE",
  status: "PAID",
  amount: "0",
  systemKey: null,
  inResult: true,
  categoryName: "Gasto",
  paidBy: "BUSINESS",
  personalMode: null,
  reimbursedAt: null,
  owner: null,
  recurring: false,
  ...e,
});
const capital = entry({
  kind: "INCOME",
  amount: "4000",
  systemKey: "OWNER_CONTRIBUTION",
  owner: "ARIEL",
  inResult: false,
});
const purchase = entry({ amount: "6000", systemKey: "PRODUCT_PURCHASE" });
const advance = entry({
  kind: "INCOME",
  amount: "2000",
  systemKey: "OWNER_ADVANCE",
  owner: "ARIEL",
  inResult: false,
});
const sale = entry({
  date: at(2),
  kind: "INCOME",
  amount: "8000",
  systemKey: "SALE",
});
const repayment = entry({
  date: at(3),
  amount: "2000",
  systemKey: "OWNER_REPAYMENT",
  owner: "ARIEL",
  inResult: false,
});

test("4,000 own cash plus a 2,000 advance pays a 6,000 purchase without inventing negative cash", () => {
  const p = cashPosition([capital, purchase, advance], at(1));
  assert.equal(p.cash, "0.00");
  assert.equal(p.owedToOwners, "2000.00");
  assert.equal(p.ownBalance, "-2000.00");
  assert.equal(p.owners.ARIEL, "2000.00");
});
test("8,000 collections leave 6,000 own balance both before and after returning the advance", () => {
  const entries = [capital, purchase, advance, sale, repayment];
  assert.equal(cashPosition(entries, at(2)).cash, "8000.00");
  assert.equal(cashPosition(entries, at(2)).ownBalance, "6000.00");
  const p = cashPosition(entries, at(3));
  assert.equal(p.cash, "6000.00");
  assert.equal(p.owedToOwners, "0.00");
  assert.equal(p.ownBalance, "6000.00");
});
test("personal expenses are subtracted once from own balance even when repaid in a later cut", () => {
  const spent = entry({
    amount: "500",
    paidBy: "MARIA",
    personalMode: "REIMBURSE",
    reimbursedAt: at(5),
  });
  assert.equal(cashPosition([capital, spent], at(2)).cash, "4000.00");
  assert.equal(cashPosition([capital, spent], at(2)).ownBalance, "3500.00");
  const p = cashPosition([capital, spent], at(5));
  assert.equal(p.cash, "3500.00");
  assert.equal(p.ownBalance, "3500.00");
  assert.equal(p.owedToOwners, "0.00");
});
test("distributions reduce retained cash while gifts, pending expenses and future entries do not leave the till", () => {
  const rows = [
    capital,
    entry({
      amount: "1000",
      systemKey: "PROFIT_DISTRIBUTION",
      inResult: false,
      owner: "MARIA",
    }),
    entry({ amount: "500", paidBy: "MARIA", personalMode: "CONTRIBUTE" }),
    entry({ amount: "999", status: "PENDING" }),
    entry({ amount: "999", status: "SKIPPED" }),
    entry({ date: at(20), kind: "INCOME", amount: "9000" }),
  ];
  assert.equal(cashPosition(rows, at(5)).ownBalance, "3000.00");
});
test("consecutive cuts carry the opening balance and include late collections exactly once", () => {
  const rounds = [
    { id: "one", name: "Ciclo 1", opensAt: at(1), closesAt: at(3) },
    { id: "two", name: "Ciclo 2", opensAt: at(2), closesAt: at(7) },
    { id: "future", name: "Futuro", opensAt: at(20), closesAt: at(25) },
  ];
  const rows = [
    capital,
    purchase,
    advance,
    { ...sale, date: at(5) },
    repayment,
  ];
  const cuts = cycleCashCuts(rows, rounds, at(10));
  assert.equal(cuts.length, 2);
  assert.equal(cuts[0].closingBalance, "-2000.00");
  assert.equal(cuts[1].openingBalance, "-2000.00");
  assert.equal(cuts[1].flow.collections, "8000.00");
  assert.equal(cuts[1].closingBalance, "6000.00");
  assert.equal(
    cuts.at(-1)!.closingBalance,
    cashPosition(rows, at(10)).ownBalance,
  );
});
test("movements after the last cycle and before the first are included and reconcile", () => {
  const cuts = cycleCashCuts(
    [capital, { ...sale, date: at(8) }],
    [{ id: "one", name: "Ciclo 1", opensAt: at(2), closesAt: at(3) }],
    at(10),
  );
  assert.equal(cuts[0].closingBalance, "4000.00");
  assert.equal(cuts[1].name, "Después del último corte");
  assert.equal(cuts[1].closingBalance, "12000.00");
});
const order = (delivered = "6") => ({
  items: [
    {
      quantity: "6",
      unitPrice: "1333.3333333333",
      totalAmount: "8000",
      allocations: [{ delivered, receiptItem: { effectiveUnitCost: "1000" } }],
    },
  ],
});
test("realized earnings use delivered lot cost rather than invoices or collections", () => {
  const full = realizedEarnings(
    [order()],
    [capital, purchase, advance, sale, repayment],
    [],
    at(5),
  );
  assert.equal(full.sales, "8000.00");
  assert.equal(full.costOfSales, "6000.00");
  assert.equal(full.net, "2000.00");
  const partial = realizedEarnings([order("3")], [purchase, sale], [], at(5));
  assert.equal(partial.sales, "4000.00");
  assert.equal(partial.costOfSales, "3000.00");
  assert.equal(partial.net, "1000.00");
  assert.equal(
    realizedEarnings([order("0")], [purchase, sale], [], at(5)).net,
    "0.00",
  );
});
test("withdrawals lower earnings, distributions lower retained earnings, neither duplicates purchase cash", () => {
  const rows = [
    purchase,
    sale,
    entry({ amount: "700" }),
    entry({
      amount: "1000",
      systemKey: "PROFIT_DISTRIBUTION",
      inResult: false,
    }),
  ];
  const withdrawals = ["LOSS", "SAMPLE", "PERSONAL"].map((reason) => ({
    reason,
    quantity: "1",
    unitCost: "50",
    date: at(2),
  }));
  const e = realizedEarnings([order()], rows, withdrawals, at(5));
  assert.equal(e.net, "1150.00");
  assert.equal(e.retained, "150.00");
  assert.equal(e.loss, "50.00");
  assert.equal(e.personal, "50.00");
  assert.equal(e.sample, "50.00");
  assert.equal(cashPosition(rows, at(5)).ownBalance, "300.00");
});
test("unknown delivered cost remains unknown, and cancelled or future operations do not create profit", () => {
  const missing = {
    items: [
      { quantity: "1", unitPrice: "50", allocations: [{ delivered: "1" }] },
    ],
  };
  assert.equal(realizedEarnings([missing], [], [], at(5)).net, null);
  assert.equal(
    realizedEarnings([{ ...order(), cancelledAt: at(2) }], [], [], at(5)).sales,
    "0.00",
  );
  const e = realizedEarnings(
    [],
    [entry({ date: at(10), amount: "500" })],
    [{ reason: "LOSS", quantity: "1", unitCost: "50", date: at(10) }],
    at(5),
  );
  assert.equal(e.net, "0.00");
});
