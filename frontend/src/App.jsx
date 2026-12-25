import React, { useEffect, useState } from "react";
import { api, getToken, setToken } from "./api.js";
import Login from "./components/Login.jsx";
import Chat from "./components/Chat.jsx";
import CartPanel from "./components/CartPanel.jsx";
import OrderTracker from "./components/OrderTracker.jsx";

function CatalogBrowser({ onCartUpdate }) {
  const [query, setQuery] = useState("");
  const [cuisine, setCuisine] = useState("");
  const [maxPrice, setMaxPrice] = useState("");
  const [results, setResults] = useState([]);
  const [menu, setMenu] = useState(null);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  async function search(e) {
    e?.preventDefault();
    setErr("");
    try {
      const res = await api.searchRestaurants({
        query: query || undefined,
        cuisine: cuisine || undefined,
        max_price: maxPrice || undefined,
        limit: 20,
      });
      setResults(res.restaurants || []);
    } catch (ex) {
      setErr(ex.message);
    }
  }

  useEffect(() => {
    search();
  }, []);

  async function openMenu(restId) {
    setErr("");
    setMsg("");
    try {
      const res = await api.getMenu(restId, false);
      setMenu(res);
    } catch (ex) {
      setErr(ex.message);
    }
  }

  async function addDish(dishId) {
    setErr("");
    setMsg("");
    try {
      const updated = await api.addToCart({ dish_id: dishId, quantity: 1 });
      onCartUpdate(updated);
      setMsg(`Added ${dishId} to cart!`);
    } catch (ex) {
      setErr(`${ex.code || "BLOCKED"}: ${ex.message}`);
    }
  }

  return (
    <div className="catalog-view">
      <form className="filter-bar" onSubmit={search}>
        <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search dish or restaurant..." />
        <select value={cuisine} onChange={(e) => setCuisine(e.target.value)}>
          <option value="">All Cuisines</option>
          {["South Indian", "North Indian", "Biryani", "Chinese", "Street Food", "Healthy", "Desserts", "Seafood"].map(
            (c) => (
              <option key={c} value={c}>{c}</option>
            )
          )}
        </select>
        <input type="number" value={maxPrice} onChange={(e) => setMaxPrice(e.target.value)} placeholder="Max ₹" />
        <button className="primary-btn" type="submit">Filter</button>
      </form>

      {msg && <div className="alert ok small">{msg}</div>}
      {err && <div className="alert error small">{err}</div>}

      <div className="catalog-grid">
        <div className="rest-list">
          {results.map((r) => (
            <button
              key={r.id}
              type="button"
              className={`rest-card ${menu?.restaurant?.id === r.id ? "active" : ""}`}
              onClick={() => openMenu(r.id)}
            >
              <div className="order-card-top">
                <strong>{r.name}</strong>
                <span className="rating-pill">★ {r.rating}</span>
              </div>
              <div className="muted small">
                {r.id} · {r.cuisine} · {r.estimated_eta_minutes}m · {r.matching_dish_count} safe dishes
              </div>
              <div className="tiny muted">{r.description}</div>
            </button>
          ))}
        </div>

        <div className="menu-pane">
          {!menu ? (
            <div className="empty-cart">Select a restaurant to view its menu & guardrail checks.</div>
          ) : (
            <>
              <h3>
                {menu.restaurant.name} ({menu.restaurant.id})
              </h3>
              <p className="muted small">
                {menu.restaurant.description} · {menu.restaurant.open_hours} ·{" "}
                {menu.restaurant.is_open ? "Open" : "Closed"}
              </p>
              <div className="dish-list">
                {menu.dishes.map((d) => (
                  <div key={d.id} className={`dish-row ${d.safe_for_user ? "" : "blocked"}`}>
                    <div>
                      <div className="cart-item-name">
                        <span className={`dot ${d.veg_type}`} /> {d.name}{" "}
                        <span className="muted small">({d.id})</span>
                      </div>
                      <div className="muted small">
                        ₹{d.price} · Spice {d.spice_level}/5 · {d.prep_minutes}m prep · ★ {d.rating}
                        {d.jain_friendly && <span className="mini-tag jain">Jain</span>}
                        {d.allergens?.length > 0 && (
                          <span className="mini-tag">{d.allergens.join(", ")}</span>
                        )}
                      </div>
                      {!d.safe_for_user && (
                        <div className="tiny danger-text">Blocked: {d.blocked_reason}</div>
                      )}
                    </div>
                    <button
                      type="button"
                      className={d.safe_for_user ? "chip active" : "chip"}
                      onClick={() => addDish(d.id)}
                    >
                      {d.safe_for_user ? "+ Add" : "Test Block"}
                    </button>
                  </div>
                ))}
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}

export default function App() {
  const [user, setUser] = useState(null);
  const [checking, setChecking] = useState(true);
  const [tab, setTab] = useState("chat");
  const [cart, setCart] = useState({ items: [], subtotal: 0 });
  const [usual, setUsual] = useState(null);
  const [activeOrderId, setActiveOrderId] = useState(null);
  const [showMcp, setShowMcp] = useState(false);
  const [copied, setCopied] = useState(false);

  async function loadWorkspace(u) {
    setUser(u);
    const [c, pref] = await Promise.all([
      api.getCart().catch(() => ({ items: [], subtotal: 0 })),
      api.getPreferences().catch(() => null),
    ]);
    setCart(c);
    setUsual(pref);
  }

  useEffect(() => {
    if (!getToken()) {
      setChecking(false);
      return;
    }
    api
      .me()
      .then((u) => loadWorkspace(u))
      .catch(() => setToken(""))
      .finally(() => setChecking(false));
  }, []);

  async function refreshProfile(updatedProfile) {
    if (updatedProfile) {
      setUser(updatedProfile);
    } else {
      const u = await api.me().catch(() => null);
      if (u) setUser(u);
    }
  }

  async function handleLogout() {
    await api.logout().catch(() => {});
    setToken("");
    setUser(null);
    setCart({ items: [], subtotal: 0 });
  }

  if (checking) return <div className="splash">Loading Twiggy Genie…</div>;
  if (!user) return <Login onAuth={loadWorkspace} />;

  const mcpUrl = `${window.location.origin}/mcp`;

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <span className="brand-dot">T</span>
          <div>
            <strong>Twiggy Genie</strong>
            <span className="brand-sub">MCP Food Agent</span>
          </div>
        </div>

        <nav className="nav-tabs">
          <button className={tab === "chat" ? "nav-btn active" : "nav-btn"} onClick={() => setTab("chat")}>
            Genie Chat
          </button>
          <button className={tab === "catalog" ? "nav-btn active" : "nav-btn"} onClick={() => setTab("catalog")}>
            Catalog
          </button>
          <button className={tab === "orders" ? "nav-btn active" : "nav-btn"} onClick={() => setTab("orders")}>
            Orders
          </button>
        </nav>

        <div className="topbar-right">
          <div className="profile-chip">
            <span className={`dot ${user.diet === "nonveg" ? "nonveg" : user.diet === "egg" || user.diet === "eggetarian" ? "egg" : "veg"}`} />
            <span>
              {user.city} · {user.diet} · ₹{user.default_budget}
            </span>
          </div>
          <button className="ghost-btn" type="button" onClick={() => setShowMcp(true)}>
            MCP Info
          </button>
          <button className="ghost-btn" type="button" onClick={handleLogout}>
            Logout
          </button>
        </div>
      </header>

      <main className="main-grid">
        <section className="main-left">
          {tab === "chat" && (
            <Chat
              user={user}
              usual={usual}
              onCartUpdate={setCart}
              onProfileUpdate={refreshProfile}
            />
          )}
          {tab === "catalog" && <CatalogBrowser onCartUpdate={setCart} />}
          {tab === "orders" && <OrderTracker activeOrderId={activeOrderId} />}
        </section>

        <CartPanel
          cart={cart}
          onCartUpdate={setCart}
          onOrderPlaced={(order) => {
            setActiveOrderId(order.id);
            setTab("orders");
            api.getPreferences().then(setUsual).catch(() => {});
          }}
        />
      </main>

      {showMcp && (
        <div className="modal-backdrop" onClick={() => setShowMcp(false)}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <h3>Connect any MCP Client</h3>
            <p className="muted small">
              Use this Streamable HTTP endpoint and your bearer token in Claude Desktop, Cursor, or MCP Inspector.
            </p>
            <div className="code-box">
              <div><strong>Endpoint:</strong> {mcpUrl}</div>
              <div><strong>Header:</strong> Authorization: Bearer {getToken().slice(0, 18)}…</div>
            </div>
            <div className="modal-actions">
              <button
                className="primary-btn"
                type="button"
                onClick={() => {
                  navigator.clipboard?.writeText(getToken());
                  setCopied(true);
                  setTimeout(() => setCopied(false), 1800);
                }}
              >
                {copied ? "Copied Token!" : "Copy Bearer Token"}
              </button>
              <button className="ghost-btn" type="button" onClick={() => setShowMcp(false)}>
                Close
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
