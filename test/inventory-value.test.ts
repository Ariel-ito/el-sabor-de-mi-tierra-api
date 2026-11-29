import test from "node:test";
import assert from "node:assert/strict";
import { inventoryValuation } from "../src/inventory-value";
import { deliveryBalances } from "../src/business-position";

const now = new Date("2026-11-28T18:00:00Z");
const lot = (extra: any = {}) => ({
  productId: "crema",
  unit: "lb",
  receivedAt: "2026-11-27T18:00:00Z",
  expiryStatus: "OK",
  onHand: "2",
  reserved: "0.5",
  available: "1.5",
  unitCost: "30",
  salePrice: "45",
  reservedSaleValue: "25",
  ...extra,
});
test("inventory separates agreed half-pound premiums from extras at catalog price", () => {
  const v = inventoryValuation([lot()], now);
  assert.deepEqual(v.free, {
    cost: "45.00",
    saleValue: "67.50",
    margin: "22.50",
    quantities: { lb: "1.5" },
  });
  assert.deepEqual(v.reserved, {
    cost: "15.00",
    saleValue: "25.00",
    margin: "10.00",
    quantities: { lb: "0.5" },
  });
  assert.deepEqual(v.total, {
    cost: "60.00",
    saleValue: "92.50",
    margin: "32.50",
    quantities: { lb: "2" },
  });
});
test("unsold purchases retain their cost without becoming a loss or earned profit", () => {
  const v = inventoryValuation(
    [
      lot({
        productId: "amazon",
        unit: "frasco",
        onHand: "20",
        available: "20",
        reserved: "0",
        reservedSaleValue: "0",
        unitCost: "1000",
        salePrice: "1500",
      }),
    ],
    now,
  );
  assert.equal(v.total.cost, "20000.00");
  assert.equal(v.total.saleValue, "30000.00");
  assert.equal(v.total.margin, "10000.00");
  assert.equal(v.reserved.cost, "0.00");
  assert.deepEqual(v.total.quantities, { frasco: "20" });
});
test("old and new lots preserve actual costs and keep units separate", () => {
  const v = inventoryValuation(
    [
      lot(),
      lot({ unitCost: "40" }),
      lot({
        productId: "amazon",
        unit: "frasco",
        onHand: "1",
        available: "1",
        reserved: "0",
        reservedSaleValue: "0",
        unitCost: "500",
        salePrice: "700",
      }),
    ],
    now,
  );
  assert.equal(v.total.cost, "640.00");
  assert.equal(v.productCount, 2);
  assert.equal(v.lotCount, 3);
  assert.deepEqual(v.total.quantities, { lb: "4", frasco: "1" });
});
test("expired stock is disclosed at cost but never offered as potential sales", () => {
  const v = inventoryValuation(
    [
      lot(),
      lot({ expiryStatus: "EXPIRED" }),
      lot({ receivedAt: "2026-12-01T00:00:00Z" }),
      lot({ onHand: "0" }),
    ],
    now,
  );
  assert.equal(v.total.cost, "60.00");
  assert.equal(v.total.saleValue, "92.50");
  assert.equal(v.expired.cost, "60.00");
  assert.equal(v.expired.saleValue, "0.00");
  assert.equal(v.physicalCost, "120.00");
  assert.equal(v.lotCount, 1);
});
test("valuation totals reconcile cents without overstating two half-cent buckets", () => {
  const v = inventoryValuation(
    [
      lot({
        onHand: "1",
        reserved: "0.5",
        available: "0.5",
        unitCost: "0.01",
        salePrice: "0.01",
        reservedSaleValue: "0.005",
      }),
    ],
    now,
  );
  assert.equal(v.total.cost, "0.01");
  assert.equal(v.total.saleValue, "0.01");
  assert.equal(
    Number(v.free.cost) + Number(v.reserved.cost),
    Number(v.total.cost),
  );
  assert.equal(
    Number(v.free.saleValue) + Number(v.reserved.saleValue),
    Number(v.total.saleValue),
  );
});
const order = (delivered: string, paid = "0", extra: any = {}) => ({
  items: [
    {
      quantity: "2",
      unitPrice: "50",
      totalAmount: null,
      allocations: [{ delivered }],
    },
  ],
  payments: paid === "0" ? [] : [{ amount: paid }],
  accountEntries: [],
  delivery: "PICKUP",
  shippingFee: "0",
  ...extra,
});
test("unpaid undelivered encargos never duplicate their reserved inventory as an asset", () => {
  assert.deepEqual(deliveryBalances([order("0")]), {
    deliveredReceivables: "0.00",
    orderAdvances: "0.00",
    pendingReceivables: "100.00",
  });
  assert.deepEqual(deliveryBalances([order("0", "100")]), {
    deliveredReceivables: "0.00",
    orderAdvances: "100.00",
    pendingReceivables: "0.00",
  });
});
test("partial delivery and payment separate actual debts, advances, and pending encargos", () => {
  assert.deepEqual(deliveryBalances([order("1", "25")]), {
    deliveredReceivables: "25.00",
    orderAdvances: "0.00",
    pendingReceivables: "50.00",
  });
  assert.deepEqual(deliveryBalances([order("1", "75")]), {
    deliveredReceivables: "0.00",
    orderAdvances: "25.00",
    pendingReceivables: "25.00",
  });
});
test("agreed totals, shipping, voids, credit payments, and moved overpayments remain distinct", () => {
  const o = order("0.5", "25", {
    items: [
      {
        quantity: "0.5",
        unitPrice: "45",
        totalAmount: "25",
        allocations: [{ delivered: "0.5" }],
      },
    ],
    payments: [
      { amount: "25", method: "CREDIT" },
      { amount: "100", voidedAt: now },
    ],
    delivery: "DELIVERY",
    shippingFee: "10",
  });
  assert.equal(deliveryBalances([o]).deliveredReceivables, "10.00");
  assert.equal(
    deliveryBalances([
      order("2", "120", { accountEntries: [{ amount: "20" }] }),
    ]).orderAdvances,
    "0.00",
  );
  assert.deepEqual(
    deliveryBalances([order("0", "100", { cancelledAt: now })]),
    {
      deliveredReceivables: "0.00",
      orderAdvances: "0.00",
      pendingReceivables: "0.00",
    },
  );
});
