import React, { useState } from "react";
import { api } from "../api.js";

export default function CartPanel({ cart, onCartUpdate, onOrderPlaced }) {
  const [preview, setPreview] = useState(null);
  const [hvStep, setHvStep] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  // Clear stale "Order placed!" banner automatically after a few seconds
  React.useEffect(() => {
    if (!msg) return;
    const t = setTimeout(() => setMsg(""), 4000);
    return () => clearTimeout(t);
  }, [msg]);

  async function updateQty(dishId, qty) {
    setErr("");
    setPreview(null);
    setHvStep(false);
    try {
      const updated = await api.addToCart({ dish_id: dishId, quantity: qty, set_quantity: true });
      onCartUpdate(updated);
    } catch (e) {
      setErr(e.message);
    }
  }

  async function handleClear() {
    setErr("");
    setPreview(null);
    setHvStep(false);
    const updated = await api.clearCart();
    onCartUpdate(updated);
  }

  async function handlePreview() {
    setErr("");
    setMsg("");
    setHvStep(false);
    setBusy(true);
    try {
      const p = await api.previewOrder();
      setPreview(p);
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  }

  async function handlePlace() {
    if (!preview) return;
    setErr("");
    setBusy(true);
    try {
      const order = await api.placeOrder(preview.confirmation_id, hvStep);
      setPreview(null);
      setHvStep(false);
      setMsg(`Order ${order.id} placed!`);
      onCartUpdate(await api.getCart());
      onOrderPlaced?.(order);
    } catch (e) {
      if (e.code === "HIGH_VALUE_CONFIRMATION_REQUIRED") {
        setHvStep(true);
        setErr(e.message);
      } else {
        setErr(e.message);
      }
    } finally {
      setBusy(false);
    }
  }

  const items = cart?.items || [];

  return (
    <aside className="cart-panel">
      <div className="cart-header">
        <h3>Live Cart</h3>
        {items.length > 0 && (
          <button type="button" className="link-btn" onClick={handleClear}>
            Clear
          </button>
        )}
      </div>

      {items.length === 0 ? (
        <div className="empty-cart">
          <p>Your cart is empty.</p>
          <span>Chat with Genie or browse the Catalog to add safe dishes.</span>
        </div>
      ) : (
        <>
          <div className="cart-rest">
            <strong>{cart.restaurant_name}</strong>
            <span className="muted">
              {cart.restaurant_id} · ETA ~{cart.estimated_eta_minutes} min
            </span>
          </div>

          <div className="cart-items">
            {items.map((it) => (
              <div key={it.dish_id} className="cart-item">
                <div className="cart-item-info">
                  <div className="cart-item-name">
                    <span className={`dot ${it.veg_type}`} /> {it.dish_name}
                  </div>
                  <div className="cart-item-meta">
                    ₹{it.unit_price} · Spice {it.spice_level}/5
                    {it.jain_friendly && <span className="mini-tag jain">Jain</span>}
                    {it.allergens?.length > 0 && (
                      <span className="mini-tag">{it.allergens.join(", ")}</span>
                    )}
                  </div>
                </div>
                <div className="qty-controls">
                  <button type="button" onClick={() => updateQty(it.dish_id, it.quantity - 1)}>
                    −
                  </button>
                  <span>{it.quantity}</span>
                  <button type="button" onClick={() => updateQty(it.dish_id, it.quantity + 1)}>
                    +
                  </button>
                </div>
                <div className="line-total">₹{it.line_total}</div>
              </div>
            ))}
          </div>

          <div className="cart-totals">
            <div>
              <span>Subtotal</span>
              <strong>₹{cart.subtotal}</strong>
            </div>
            <div className="muted small">Deliver to: {cart.delivery_address}</div>
          </div>

          {cart.budget_warning && <div className="alert warn small">{cart.budget_warning}</div>}
          {cart.requires_high_value_confirm && (
            <div className="alert warn small">
              Orders above ₹2,000 require a second explicit confirmation.
            </div>
          )}

          {preview ? (
            <div className="preview-box">
              <div className="preview-title">Confirmation Ready</div>
              <div className="small muted">ID: {preview.confirmation_id.slice(0, 14)}…</div>
              <div className="small">
                Total: <strong>₹{preview.total_amount}</strong> · ETA {preview.eta_minutes}m
              </div>
              {preview.warnings?.map((w, i) => (
                <div key={i} className="alert warn small">{w}</div>
              ))}
              <button className="primary-btn" type="button" onClick={handlePlace} disabled={busy}>
                {busy
                  ? "Placing..."
                  : hvStep
                  ? "Confirm Again & Place High-Value Order"
                  : "Confirm & Place Order"}
              </button>
              <button className="ghost-btn full" type="button" onClick={() => { setPreview(null); setHvStep(false); }}>
                Cancel Preview
              </button>
            </div>
          ) : (
            <button className="primary-btn" type="button" onClick={handlePreview} disabled={busy}>
              {busy ? "Checking guardrails..." : "Preview Order"}
            </button>
          )}
        </>
      )}

      {msg && <div className="alert ok small">{msg}</div>}
      {err && <div className="alert error small">{err}</div>}
    </aside>
  );
}
