"use client";

import type { InventoryOrder } from "@/lib/inventory";

interface OrdersTableProps {
  orders: InventoryOrder[];
}

function formatDate(value: string): string {
  const date = new Date(value);

  if (Number.isNaN(date.getTime())) {
    return value;
  }

  return new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(date);
}

export default function OrdersTable({ orders }: OrdersTableProps) {
  return (
    <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white shadow-sm">
      <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
        <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-600">
          <tr>
            <th className="px-4 py-3 font-semibold">Date</th>
            <th className="px-4 py-3 font-semibold">Movement</th>
            <th className="px-4 py-3 font-semibold">Product</th>
            <th className="px-4 py-3 font-semibold">Warehouse</th>
            <th className="px-4 py-3 font-semibold">Quantity</th>
            <th className="px-4 py-3 font-semibold">Details</th>
            <th className="px-4 py-3 font-semibold">Created by</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {orders.map((order) => {
            const inbound = order.order_type === "inbound";

            return (
              <tr
                key={`${order.order_type}-${order.id}`}
                className="align-top hover:bg-slate-50/70"
              >
                <td className="whitespace-nowrap px-4 py-4 text-slate-600">
                  {formatDate(order.created_at)}
                </td>
                <td className="px-4 py-4">
                  <span
                    className={`inline-flex rounded-full px-2.5 py-1 text-xs font-semibold ring-1 ring-inset ${
                      inbound
                        ? "bg-emerald-50 text-emerald-700 ring-emerald-200"
                        : "bg-blue-50 text-blue-700 ring-blue-200"
                    }`}
                  >
                    {inbound ? "Inbound" : "Outbound"}
                  </span>
                  {!inbound && order.exit_type && (
                    <p className="mt-1 text-xs capitalize text-slate-500">
                      {order.exit_type}
                    </p>
                  )}
                </td>
                <td className="px-4 py-4">
                  <p className="font-semibold text-slate-950">
                    {order.product_name}
                  </p>
                  <p className="mt-1 font-mono text-xs text-slate-500">
                    {order.product_sku}
                  </p>
                </td>
                <td className="px-4 py-4 font-semibold text-slate-700">
                  {order.warehouse}
                </td>
                <td className="px-4 py-4 text-lg font-bold tabular-nums text-slate-950">
                  {order.quantity}
                </td>
                <td className="px-4 py-4 text-slate-600">
                  {inbound ? (
                    <span>
                      Reference:{" "}
                      <strong className="font-medium text-slate-800">
                        {order.reference ?? "—"}
                      </strong>
                    </span>
                  ) : order.exit_type === "dispatch" ? (
                    <span>
                      Tracking:{" "}
                      <strong className="font-medium text-slate-800">
                        {order.tracking_number ?? "—"}
                      </strong>
                    </span>
                  ) : (
                    <span>Confirmed loss</span>
                  )}
                </td>
                <td className="px-4 py-4">
                  <code className="break-all rounded bg-slate-100 px-2 py-1 text-xs text-slate-700">
                    {order.user_uuid}
                  </code>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
