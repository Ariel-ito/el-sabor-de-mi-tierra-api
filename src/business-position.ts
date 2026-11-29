import { Prisma } from "@prisma/client";
import { decimal, money, orderBalance, saleTotal, shippingOf } from "./math";

// Undelivered stock remains an asset. Do not also count the customer's full
// encargo as a receivable: only delivered value can be owed for that asset.
export function deliveryBalances(orders: any[]) {
  let receivables = decimal(0),
    advances = decimal(0),
    pending = decimal(0);
  for (const order of orders) {
    if (order.cancelledAt) continue;
    let deliveredValue = decimal(0),
      anyDelivered = false;
    for (const item of order.items) {
      const delivered = Prisma.Decimal.min(
        item.quantity,
        (item.allocations ?? []).reduce(
          (s: Prisma.Decimal, a: any) => s.add(a.delivered),
          decimal(0),
        ),
      );
      if (delivered.gt(0)) anyDelivered = true;
      if (decimal(item.quantity).gt(0))
        deliveredValue = deliveredValue.add(
          decimal(saleTotal(item)).mul(delivered).div(item.quantity),
        );
    }
    // The order's delivery charge is earned with its first delivery.
    if (anyDelivered) deliveredValue = deliveredValue.add(shippingOf(order));
    deliveredValue = decimal(money(deliveredValue));
    const balance = orderBalance(order);
    // Overpayments live in customer credit; leave them out of advances here.
    const total = order.items
      .reduce((s: Prisma.Decimal, i: any) => s.add(saleTotal(i)), decimal(0))
      .add(shippingOf(order));
    const paid = Prisma.Decimal.min(balance.paid, total);
    const owed = Prisma.Decimal.max(0, deliveredValue.sub(paid));
    receivables = receivables.add(owed);
    advances = advances.add(Prisma.Decimal.max(0, paid.sub(deliveredValue)));
    pending = pending.add(Prisma.Decimal.max(0, balance.balance.sub(owed)));
  }
  return {
    deliveredReceivables: money(receivables),
    orderAdvances: money(advances),
    pendingReceivables: money(pending),
  };
}
