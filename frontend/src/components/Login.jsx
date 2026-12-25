import React, { useState } from "react";
import { api, setToken } from "../api.js";

const CITIES = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"];
const DIETS = [
  { value: "veg", label: "Veg" },
  { value: "jain", label: "Jain" },
  { value: "eggetarian", label: "Eggetarian" },
  { value: "nonveg", label: "Non-Veg" },
];
const ALLERGENS = ["dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish"];

const DEMO_ACCOUNTS = [
  {
    label: "Priya (Veg · No Peanut · Bengaluru)",
    email: "priya@twiggy.demo",
    password: "twiggy-demo-password",
  },
  {
    label: "Aarav (Jain · No Gluten · Mumbai)",
    email: "aarav@twiggy.demo",
    password: "twiggy-demo-password",
  },
  {
    label: "Karthik (Non-Veg · No Shellfish · Chennai)",
    email: "karthik@twiggy.demo",
    password: "twiggy-demo-password",
  },
];

export default function Login({ onAuth }) {
  const [mode, setMode] = useState("login");
  const [email, setEmail] = useState("priya@twiggy.demo");
  const [password, setPassword] = useState("twiggy-demo-password");
  const [name, setName] = useState("");
  const [city, setCity] = useState("Bengaluru");
  const [addressText, setAddressText] = useState("");
  const [diet, setDiet] = useState("veg");
  const [allergens, setAllergens] = useState(["peanut"]);
  const [budget, setBudget] = useState(500);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const toggleAllergen = (a) => {
    setAllergens((prev) => (prev.includes(a) ? prev.filter((x) => x !== a) : [...prev, a]));
  };

  async function submit(e) {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      const res =
        mode === "login"
          ? await api.login({ email, password })
          : await api.signup({
              email,
              password,
              name: name || email.split("@")[0],
              city,
              address_text: addressText || `Central ${city}`,
              diet,
              allergens,
              default_budget: Number(budget) || 500,
            });
      setToken(res.token);
      onAuth(res.user);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  async function quickLogin(acc) {
    setError("");
    setLoading(true);
    try {
      const res = await api.login({ email: acc.email, password: acc.password });
      setToken(res.token);
      onAuth(res.user);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="login-page">
      <div className="login-hero">
        <div className="brand-pill">Twiggy Genie · MCP</div>
        <h1>Order safe, delicious food from any AI assistant.</h1>
        <p>
          Guardrails run in server code — never breaks your diet, never adds an allergen, asks twice
          above ₹2,000, and ignores prompt injections hidden in restaurant data.
        </p>
        <div className="demo-box">
          <div className="demo-title">One-click demo accounts</div>
          {DEMO_ACCOUNTS.map((acc) => (
            <button
              key={acc.email}
              className="demo-btn"
              type="button"
              onClick={() => quickLogin(acc)}
              disabled={loading}
            >
              <span>{acc.label}</span>
              <span className="arrow">→</span>
            </button>
          ))}
        </div>
      </div>

      <div className="login-card">
        <div className="tabs-row">
          <button
            className={mode === "login" ? "tab active" : "tab"}
            onClick={() => setMode("login")}
            type="button"
          >
            Sign In
          </button>
          <button
            className={mode === "signup" ? "tab active" : "tab"}
            onClick={() => setMode("signup")}
            type="button"
          >
            Create Account
          </button>
        </div>

        <form onSubmit={submit} className="auth-form">
          {mode === "signup" && (
            <label>
              Full Name
              <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Ananya Rao" required />
            </label>
          )}
          <label>
            Email
            <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
          </label>
          <label>
            Password
            <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} minLength={6} required />
          </label>

          {mode === "signup" && (
            <>
              <div className="form-grid-2">
                <label>
                  City
                  <select value={city} onChange={(e) => setCity(e.target.value)}>
                    {CITIES.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Default Budget (₹)
                  <input
                    type="number"
                    min={50}
                    max={50000}
                    value={budget}
                    onChange={(e) => setBudget(e.target.value)}
                  />
                </label>
              </div>
              <label>
                Delivery Address
                <input
                  value={addressText}
                  onChange={(e) => setAddressText(e.target.value)}
                  placeholder={`Indiranagar, ${city}`}
                />
              </label>
              <label>
                Diet
                <div className="pill-group">
                  {DIETS.map((d) => (
                    <button
                      key={d.value}
                      type="button"
                      className={diet === d.value ? "chip active" : "chip"}
                      onClick={() => setDiet(d.value)}
                    >
                      {d.label}
                    </button>
                  ))}
                </div>
              </label>
              <label>
                Allergens (hard-blocked)
                <div className="pill-group">
                  {ALLERGENS.map((a) => (
                    <button
                      key={a}
                      type="button"
                      className={allergens.includes(a) ? "chip danger active" : "chip"}
                      onClick={() => toggleAllergen(a)}
                    >
                      {a.replace("_", " ")}
                    </button>
                  ))}
                </div>
              </label>
            </>
          )}

          {error && <div className="alert error">{error}</div>}
          <button className="primary-btn" type="submit" disabled={loading}>
            {loading ? "Please wait..." : mode === "login" ? "Sign In to Genie" : "Create Account"}
          </button>
        </form>
      </div>
    </div>
  );
}
