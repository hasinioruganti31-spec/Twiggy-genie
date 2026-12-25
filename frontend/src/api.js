const TOKEN_KEY = "twiggy_genie_token";

export function getToken() {
  return localStorage.getItem(TOKEN_KEY) || "";
}

export function setToken(token) {
  if (token) {
    localStorage.setItem(TOKEN_KEY, token);
  } else {
    localStorage.removeItem(TOKEN_KEY);
  }
}

async function request(path, options = {}) {
  const token = getToken();
  const headers = {
    "Content-Type": "application/json",
    ...(options.headers || {}),
  };
  if (token) headers.Authorization = `Bearer ${token}`;

  const res = await fetch(path, { ...options, headers });
  const text = await res.text();
  let data = {};
  try {
    data = text ? JSON.parse(text) : {};
  } catch {
    data = { message: text };
  }
  if (!res.ok) {
    const err = new Error(data.message || `Request failed (${res.status})`);
    err.code = data.code || "HTTP_ERROR";
    err.status = res.status;
    err.details = data.details;
    throw err;
  }
  return data;
}

export const api = {
  health: () => request("/health"),
  signup: (payload) => request("/api/auth/signup", { method: "POST", body: JSON.stringify(payload) }),
  login: (payload) => request("/api/auth/login", { method: "POST", body: JSON.stringify(payload) }),
  logout: () => request("/api/auth/logout", { method: "POST" }),
  me: () => request("/api/auth/me"),
  updateProfile: (payload) => request("/api/auth/profile", { method: "PATCH", body: JSON.stringify(payload) }),
  cities: () => request("/api/cities"),
  searchRestaurants: (params = {}) => {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") qs.set(k, String(v));
    });
    return request(`/api/restaurants?${qs.toString()}`);
  },
  getMenu: (restaurantId, safeOnly = true) =>
    request(`/api/restaurants/${encodeURIComponent(restaurantId)}/menu?safe_only=${safeOnly}`),
  getCart: () => request("/api/cart"),
  addToCart: (payload) => request("/api/cart/items", { method: "POST", body: JSON.stringify(payload) }),
  clearCart: () => request("/api/cart", { method: "DELETE" }),
  previewOrder: (requestMaxTotal = null) =>
    request("/api/orders/preview", {
      method: "POST",
      body: JSON.stringify(requestMaxTotal ? { request_max_total: requestMaxTotal } : {}),
    }),
  placeOrder: (confirmationId, confirmHighValue = false) =>
    request("/api/orders", {
      method: "POST",
      body: JSON.stringify({ confirmation_id: confirmationId, confirm_high_value: confirmHighValue }),
    }),
  listOrders: () => request("/api/orders"),
  trackOrder: (orderId) => request(`/api/orders/${encodeURIComponent(orderId)}`),
  cancelOrder: (orderId, reason = "Cancelled by user") =>
    request(`/api/orders/${encodeURIComponent(orderId)}/cancel`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),
  getPreferences: () => request("/api/orders/preferences/usual"),
  getChatHistory: (sessionId) =>
    request(sessionId ? `/api/chat/history?session_id=${encodeURIComponent(sessionId)}` : "/api/chat/history"),
  resetChat: () => request("/api/chat/reset", { method: "POST" }),
};

export async function streamChat({ message, sessionId, onEvent }) {
  const token = getToken();
  const res = await fetch("/api/chat", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify({ message, session_id: sessionId || null }),
  });

  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw new Error(data.message || `Chat request failed (${res.status})`);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const chunks = buffer.split("\n\n");
    buffer = chunks.pop() || "";

    for (const chunk of chunks) {
      const lines = chunk.split("\n");
      let eventName = "message";
      let dataLine = "";
      for (const line of lines) {
        if (line.startsWith("event:")) eventName = line.slice(6).trim();
        if (line.startsWith("data:")) dataLine += line.slice(5).trim();
      }
      if (!dataLine) continue;
      try {
        onEvent(eventName, JSON.parse(dataLine));
      } catch {
        onEvent(eventName, { text: dataLine });
      }
    }
  }
}

export function subscribeOrderStream(orderId, onStatus, onDone) {
  const token = getToken();
  const url = `/api/orders/${encodeURIComponent(orderId)}/stream?token=${encodeURIComponent(token)}`;
  const es = new EventSource(url);
  es.addEventListener("status", (e) => {
    try {
      onStatus(JSON.parse(e.data));
    } catch {
      /* ignore */
    }
  });
  es.addEventListener("done", (e) => {
    try {
      onDone?.(JSON.parse(e.data));
    } catch {
      /* ignore */
    }
    es.close();
  });
  es.onerror = () => es.close();
  return () => es.close();
}
