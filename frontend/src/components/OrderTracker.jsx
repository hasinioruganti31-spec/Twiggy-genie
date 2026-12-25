import React, { useEffect, useState } from "react";
import { api, subscribeOrderStream } from "../api.js";

const STAGES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];

export default function OrderTracker({ activeOrderId }) {
  const [orders, setOrders] = useState([]);
  const [selected, setSelected] = useState(null);
  const [err, setErr] = useState("");

  async function refresh() {
    try {
      const list = await api.listOrders();
      setOrders(list);
      if (activeOrderId) {
        const hit = list.find((o) => o.id === activeOrderId);
        if (hit) setSelected(hit);
      } else if (!selected && list.length > 0) {
        setSelected(list[0]);
      }
    } catch (e) {
      setErr(e.message);
    }
  }

  useEffect(() => {
    refresh();
  }, [activeOrderId]);

  useEffect(() => {
    if (!selected?.id) return;
    if (selected.status === "DELIVERED" || selected.status === "CANCELLED") return;
    const unsub = subscribeOrderStream(
      selected.id,
      (updated) => {
        setSelected(updated);
        setOrders((prev) => prev.map((o) => (o.id === updated.id ? updated : o)));
      },
      () => refresh()
    );
    return unsub;
  }, [selected?.id, selected?.status]);

  async function handleCancel(orderId) {
    setErr("");
    try {
      const updated = await api.cancelOrder(orderId, "Cancelled from Order Tracker");
      setSelected(updated);
      setOrders((prev) => prev.map((o) => (o.id === updated.id ? updated : o)));
    } catch (e) {
      setErr(e.message);
    }
  }

  const stageIdx = selected ? STAGES.indexOf(selected.status) : -1;

  return (
    <div className="orders-view">
      <div className="orders-list">
        <div className="panel-head">
          <h3>Your Orders</h3>
          <button className="ghost-btn" type="button" onClick={refresh}>
            Refresh
          </button>
        </div>
        {orders.length === 0 ? (
          <p className="muted">No orders yet. Place one via Genie Chat or your cart.</p>
        ) : (
          orders.map((o) => (
            <button
              key={o.id}
              type="button"
              className={`order-card ${selected?.id === o.id ? "active" : ""}`}
              onClick={() => setSelected(o)}
            >
              <div className="order-card-top">
                <strong>{o.restaurant_name}</strong>
                <span className={`status-pill ${o.status.toLowerCase()}`}>{o.status}</span>
              </div>
              <div className="muted small">
                {o.id} · ₹{o.total_amount} · {o.items.length} item(s)
              </div>
            </button>
          ))
        )}
      </div>

      <div className="order-detail">
        {err && <div className="alert error small">{err}</div>}
        {!selected ? (
          <div className="empty-cart">Select an order to view live SSE tracking.</div>
        ) : (
          <>
            <div className="panel-head">
              <div>
                <h2>{selected.restaurant_name}</h2>
                <p className="muted">
                  {selected.id} · ETA ~{selected.eta_minutes} min · Deliver to{" "}
                  {selected.delivery_address}
                </p>
              </div>
              {selected.can_cancel && (
                <button
                  type="button"
                  className="danger-btn"
                  onClick={() => handleCancel(selected.id)}
                >
                  Cancel Order
                </button>
              )}
            </div>

            {selected.status === "CANCELLED" ? (
              <div className="alert error">
                Order cancelled{selected.cancel_reason ? `: ${selected.cancel_reason}` : "."}
              </div>
            ) : (
              <div className="stepper">
                {STAGES.map((st, idx) => (
                  <div key={st} className={`step ${idx <= stageIdx ? "done" : ""}`}>
                    <div className="step-dot">{idx <= stageIdx ? "✓" : idx + 1}</div>
                    <div className="step-label">{st.replaceAll("_", " ")}</div>
                  </div>
                ))}
              </div>
            )}

            <div className="order-items-box">
              <h4>Items</h4>
              {selected.items.map((it, idx) => (
                <div key={idx} className="order-item-row">
                  <span>
                    {it.quantity}× {it.dish_name}
                  </span>
                  <strong>₹{it.line_total}</strong>
                </div>
              ))}
              <div className="order-total-row">
                <span>Total</span>
                <strong>₹{selected.total_amount}</strong>
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
