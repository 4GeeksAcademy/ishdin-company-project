"use client";

import dynamic from "next/dynamic";
import { useCallback, useEffect, useMemo, useState } from "react";

import { getOrders, InventoryApiError } from "@/lib/inventory";
import type { InventoryOrder, OrderType } from "@/lib/inventory";

const OrdersTable = dynamic(
  () => import("@/components/inventory/OrdersTable"),
  {
    loading: () => (
      <p
        className="rounded-lg border border-slate-200 bg-white p-5 text-sm text-slate-600"
        role="status"
      >
        Loading order table...
      </p>
    ),
  },
);

export default function InventoryOrdersPage() {
  const [orders, setOrders] = useState<InventoryOrder[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [typeFilter, setTypeFilter] = useState<"all" | OrderType>("all");

  const loadOrders = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      setOrders(await getOrders());
    } catch (cause) {
      setError(
        cause instanceof InventoryApiError
          ? cause.message
          : "Unable to load inventory order history. Check your connection and try again.",
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadOrders();
  }, [loadOrders]);

  const visibleOrders = useMemo(
    () => (typeFilter === "all" ? orders : orders.filter((order) => order.order_type === typeFilter)),
    [orders, typeFilter],
  );

  return (
    <section className="space-y-5" aria-labelledby="orders-heading">
      <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
        <div>
          <h2 id="orders-heading" className="text-2xl font-bold text-slate-950">Inventory order history</h2>
          <p className="mt-1 text-sm text-slate-600">Read-only audit trail of goods receipts, dispatches, and confirmed losses.</p>
        </div>
        <button
          type="button"
          onClick={() => void loadOrders()}
          disabled={loading}
          className="min-h-10 rounded-lg border border-slate-300 bg-white px-4 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:cursor-wait disabled:opacity-60"
        >
          {loading ? "Refreshing..." : "Refresh history"}
        </button>
      </div>

      <label className="block max-w-xs text-sm font-semibold text-slate-800" htmlFor="order-type-filter">
        Movement type
        <select
          id="order-type-filter"
          value={typeFilter}
          onChange={(event) => setTypeFilter(event.target.value as "all" | OrderType)}
          className="mt-1.5 h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm"
        >
          <option value="all">All movements</option>
          <option value="inbound">Inbound only</option>
          <option value="outbound">Outbound only</option>
        </select>
      </label>

      {error && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-red-200 bg-red-50 p-4" role="alert">
          <p className="text-sm text-red-700">{error}</p>
          <button type="button" onClick={() => void loadOrders()} className="rounded-lg border border-red-300 bg-white px-3 py-2 text-sm font-semibold text-red-800">Try again</button>
        </div>
      )}

      {loading && orders.length === 0 ? (
        <p className="rounded-lg border border-slate-200 bg-white p-5 text-sm text-slate-600" role="status">Loading order history...</p>
      ) : !error && visibleOrders.length === 0 ? (
        <p className="rounded-lg border border-slate-200 bg-white p-5 text-sm text-slate-600">No inventory movements found.</p>
      ) : (
        <OrdersTable orders={visibleOrders} />
      )}
    </section>
  );
}
