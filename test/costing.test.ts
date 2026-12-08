import test from "node:test";
import assert from "node:assert/strict";
import { cycleCosts, lineCost } from "../src/costing";
test("cycles sold in jars have profit even when there is no per-pound average", () => {
  const view = cycleCosts(
    "r",
    [
      {
        items: [
          {
            productId: "jar",
            supplierId: "s",
            product: { name: "Crema en frasco", unit: "frasco" },
            quantity: "8",
            unitPrice: "1000",
            estimatedUnitCost: "750",
            allocations: [
              { quantity: "8", receiptItem: { effectiveUnitCost: "750" } },
            ],
          },
        ],
      },
    ],
    [],
  );
  assert.equal(view.costing.unitCost, null);
  assert.equal(view.costing.costSources.missing, "0");
  assert.equal(view.result, "2000.00");
});
test("a cycle with only stock losses reports its loss rather than a missing cost", () => {
  const view = cycleCosts(
    "r",
    [],
    [
      {
        productId: "q",
        supplierId: "s",
        roundId: "r",
        quantity: "2",
        unitCost: "50",
        withdrawals: [{ reason: "LOSS", quantity: "1" }],
      },
    ],
  );
  assert.equal(view.result, "-50.00");
});
const lots = [
  {
    productId: "q",
    supplierId: "s",
    roundId: "r",
    quantity: "4",
    unitCost: "60",
  },
  {
    productId: "q",
    supplierId: "s",
    roundId: "r",
    quantity: "1",
    unitCost: "70",
  },
  {
    productId: "q",
    supplierId: "other",
    roundId: "r",
    quantity: "9",
    unitCost: "10",
  },
];
const item = (extra: any = {}) => ({
  productId: "q",
  supplierId: "s",
  quantity: "2",
  unitPrice: "90",
  estimatedUnitCost: "50",
  product: { name: "Queso" },
  ...extra,
});
test("assigned lots give real cost; the rest uses the cycle average", () => {
  const c = lineCost(
    item({
      allocations: [
        { quantity: "0.5", receiptItem: { effectiveUnitCost: "58" } },
      ],
    }),
    "r",
    lots,
  );
  assert.equal(c.lot.toString(), "0.5");
  assert.equal(c.cycle.toString(), "1.5");
  assert.equal(c.estimate.toString(), "0");
  assert.equal(c.cost.toString(), "122");
});
test("without cycle receipts the saved estimate fills in, else it is missing", () => {
  assert.equal(lineCost(item(), "other-round", lots).estimate.toString(), "2");
  const missing = lineCost(
    item({ estimatedUnitCost: null }),
    "other-round",
    lots,
  );
  assert.equal(missing.cost.toString(), "0");
  const view = cycleCosts(
    "x",
    [{ items: [item({ estimatedUnitCost: null })] }],
    [],
  );
  assert.equal(view.costing.unitCost, null);
  assert.equal(view.costing.marginPerLb, null);
  assert.equal(view.costing.costSources.missing, "2");
});
test("cycle view reports price, cost and margin per pound by product", () => {
  const view = cycleCosts(
    "r",
    [{ items: [item(), item({ quantity: "1", unitPrice: "96" })] }],
    lots,
  );
  const q = view.productCosts[0];
  assert.equal(q.quantity, "3");
  assert.equal(q.sales, "276.00");
  assert.equal(q.unitPrice, "92.00");
  assert.equal(q.unitCost, "62.00");
  assert.equal(q.marginPerLb, "30.00");
  assert.equal(q.costSources.cycle, "3");
});
test("absorbed cost values losses and samples at lot cost and keeps free stock apart", () => {
  const view = cycleCosts(
    "r",
    [
      {
        items: [
          item({
            quantity: "1",
            allocations: [
              { quantity: "1", receiptItem: { effectiveUnitCost: "60" } },
            ],
          }),
        ],
      },
    ],
    [
      {
        productId: "q",
        supplierId: "s",
        roundId: "r",
        quantity: "5",
        unitCost: "60",
        free: "1",
        withdrawals: [
          { reason: "LOSS", quantity: "2" },
          { reason: "SAMPLE", quantity: "1" },
        ],
      },
      {
        productId: "q",
        supplierId: "s",
        roundId: "other",
        quantity: "3",
        unitCost: "50",
        free: "3",
        withdrawals: [{ reason: "LOSS", quantity: "3" }],
      },
    ],
  );
  assert.equal(view.absorbed.loss.cost, "120.00");
  assert.equal(view.absorbed.sample.pounds, "1");
  assert.equal(view.absorbed.total, "180.00");
  assert.equal(view.absorbed.kept.cost, "60.00");
  assert.equal(view.result, "-150.00");
});
test("each product carries loss, samples and personal consumption, even unsold", () => {
  const view = cycleCosts(
    "r",
    [{ items: [item()] }],
    [
      {
        productId: "q",
        supplierId: "s",
        roundId: "r",
        quantity: "5",
        unitCost: "60",
        withdrawals: [
          { reason: "LOSS", quantity: "0.5" },
          { reason: "SAMPLE", quantity: "1" },
          { reason: "PERSONAL", quantity: "1" },
        ],
      },
      {
        productId: "c",
        supplierId: "s",
        roundId: "r",
        quantity: "2",
        unitCost: "40",
        name: "Crema",
        category: "Lácteos",
        withdrawals: [{ reason: "PERSONAL", quantity: "2" }],
      },
    ],
  );
  const q = view.productCosts.find((p) => p.productId === "q")!;
  const c = view.productCosts.find((p) => p.productId === "c")!;
  assert.deepEqual([q.loss, q.sample, q.personal], ["30.00", "60.00", "60.00"]);
  assert.deepEqual(
    [c.name, c.sales, c.personal, c.orders],
    ["Crema", "0.00", "80.00", 0],
  );
});
test("each customer's sales, cost, shipping and balance; no cost while missing", () => {
  const order = (customerId: string, extra: any = {}) => ({
    customerId,
    customer: { name: customerId.toUpperCase() },
    delivery: "DELIVERY",
    shippingFee: "30",
    payments: [{ amount: "100" }],
    ...extra,
  });
  const view = cycleCosts(
    "r",
    [
      order("ana", { items: [item()] }),
      order("ana", { items: [item({ quantity: "1" })], delivery: "PICKUP" }),
      order("beto", {
        items: [item({ estimatedUnitCost: null, supplierId: "x" })],
      }),
      order("ana", { items: [], cancelledAt: new Date() }),
    ],
    lots,
  );
  const [ana, beto] = view.customerCosts;
  assert.equal(ana.name, "ANA");
  assert.equal(ana.orders, 2);
  assert.equal(ana.sales, "270.00");
  assert.equal(ana.cost, "186.00");
  assert.equal(ana.shipping, "30.00");
  assert.equal(ana.balance, "110.00");
  assert.equal(beto.cost, null);
});
