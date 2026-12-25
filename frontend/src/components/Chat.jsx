import React, { useEffect, useRef, useState } from "react";
import { api, streamChat } from "../api.js";
import ToolTrace from "./ToolTrace.jsx";

const QUICK_PROMPTS = [
  "Order something spicy under ₹300 that arrives in 30 minutes",
  "Kuch halka aur tasty dikhao under ₹250",
  "Chinese food, I am allergic to soy",
  "Something nice",
  "Make it two",
];

export default function Chat({ user, onCartUpdate, onProfileUpdate, usual }) {
  const [sessionId, setSessionId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const [listening, setListening] = useState(false);
  const [voiceReply, setVoiceReply] = useState(false);
  const bottomRef = useRef(null);
  const recognitionRef = useRef(null);
  const voiceReplyRef = useRef(false);

  useEffect(() => {
    voiceReplyRef.current = voiceReply;
    if (!voiceReply && typeof window !== "undefined" && "speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
  }, [voiceReply]);

  useEffect(() => {
    return () => {
      recognitionRef.current?.stop();
      if (typeof window !== "undefined" && "speechSynthesis" in window) {
        window.speechSynthesis.cancel();
      }
    };
  }, []);

  function speakText(text) {
    if (!voiceReplyRef.current || !text || typeof window === "undefined" || !("speechSynthesis" in window)) {
      return;
    }
    window.speechSynthesis.cancel();
    const clean = text.replace(/[*_`#]/g, "").slice(0, 600);
    const utterance = new SpeechSynthesisUtterance(clean);
    utterance.lang = "en-IN";
    window.speechSynthesis.speak(utterance);
  }

  function toggleVoiceInput() {
    if (listening) {
      recognitionRef.current?.stop();
      setListening(false);
      return;
    }
    const SpeechRec =
      typeof window !== "undefined" && (window.SpeechRecognition || window.webkitSpeechRecognition);
    if (!SpeechRec) {
      setError("Voice input is not supported in this browser. Please use Chrome or Edge on localhost/HTTPS.");
      return;
    }
    setError("");
    const recognition = new SpeechRec();
    recognition.lang = "en-IN";
    recognition.interimResults = true;
    recognition.maxAlternatives = 1;

    let finalTranscript = "";
    recognition.onresult = (event) => {
      let interim = "";
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const transcript = event.results[i][0].transcript;
        if (event.results[i].isFinal) {
          finalTranscript += transcript;
        } else {
          interim += transcript;
        }
      }
      setInput((finalTranscript || interim).trim());
    };
    recognition.onerror = (event) => {
      setListening(false);
      if (event.error !== "aborted") {
        setError(`Voice error: ${event.error}. Check microphone permissions in your browser.`);
      }
    };
    recognition.onend = () => {
      setListening(false);
      const spoken = finalTranscript.trim();
      if (spoken) {
        send(spoken);
      }
    };

    recognitionRef.current = recognition;
    setListening(true);
    recognition.start();
  }

  useEffect(() => {
    api
      .getChatHistory()
      .then((res) => {
        setSessionId(res.session_id);
        setMessages(res.messages || []);
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, sending]);

  async function send(text) {
    const trimmed = (text ?? input).trim();
    if (!trimmed || sending) return;
    setInput("");
    setError("");
    setSending(true);
    setStatus("Thinking...");

    const userMsg = { id: `u_${Date.now()}`, role: "user", content: trimmed, tool_calls: [] };
    const assistantId = `a_${Date.now()}`;
    const assistantPlaceholder = { id: assistantId, role: "assistant", content: "", tool_calls: [] };
    setMessages((prev) => [...prev, userMsg, assistantPlaceholder]);

    let collectedTools = [];
    let streamedText = "";

    try {
      await streamChat({
        message: trimmed,
        sessionId,
        onEvent: (event, data) => {
          if (event === "status") {
            if (data.session_id) setSessionId(data.session_id);
            setStatus(data.message || "Working...");
          } else if (event === "tool_call") {
            collectedTools = [...collectedTools, data];
            setMessages((prev) =>
              prev.map((m) => (m.id === assistantId ? { ...m, tool_calls: collectedTools } : m))
            );
          } else if (event === "profile_updated") {
            onProfileUpdate?.();
          } else if (event === "token") {
            streamedText += data.text || "";
            setMessages((prev) =>
              prev.map((m) => (m.id === assistantId ? { ...m, content: streamedText } : m))
            );
          } else if (event === "cart_update") {
            onCartUpdate?.(data);
          } else if (event === "done") {
            if (data.session_id) setSessionId(data.session_id);
            if (data.profile) onProfileUpdate?.(data.profile);
            const finalReply = streamedText || data.reply || "";
            if (!streamedText && data.reply) {
              setMessages((prev) =>
                prev.map((m) => (m.id === assistantId ? { ...m, content: data.reply } : m))
              );
            }
            speakText(finalReply);
          } else if (event === "error") {
            setError(data.message || "Genie encountered an error.");
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId
                  ? { ...m, content: `⚠️ ${data.message || "Unable to respond right now."}` }
                  : m
              )
            );
          }
        },
      });
    } catch (err) {
      setError(err.message);
      setMessages((prev) =>
        prev.map((m) => (m.id === assistantId ? { ...m, content: `⚠️ ${err.message}` } : m))
      );
    } finally {
      setSending(false);
      setStatus("");
    }
  }

  async function resetConversation() {
    const res = await api.resetChat();
    setSessionId(res.session_id);
    setMessages([]);
    setError("");
  }

  return (
    <div className="chat-panel">
      <div className="chat-header">
        <div>
          <h2>Genie Chat</h2>
        </div>
        <div style={{ display: "flex", gap: "8px", alignItems: "center" }}>
          <button
            className={`ghost-btn${voiceReply ? " active" : ""}`}
            type="button"
            onClick={() => setVoiceReply((v) => !v)}
            title="Toggle spoken replies"
            style={{ whiteSpace: "nowrap" }}
          >
            {voiceReply ? "🔊 Voice On" : "🔇 Voice Off"}
          </button>
          <button className="ghost-btn" type="button" onClick={resetConversation}>
            New Chat
          </button>
        </div>
      </div>

      {usual?.has_history && (
        <div className="usual-banner">
          <span>
            ✨ Welcome back! Your usual from{" "}
            <strong>{usual.usual_restaurant.restaurant_name}</strong>:{" "}
            {usual.usual_dishes[0]?.dish_name}
          </span>
          <button
            type="button"
            className="chip active"
            onClick={() =>
              send(`Order my usual ${usual.usual_dishes[0]?.dish_name} from ${usual.usual_restaurant.restaurant_name}`)
            }
          >
            Reorder usual
          </button>
        </div>
      )}

      <div className="chat-messages">
        {messages.length === 0 && (
          <div className="empty-chat">
            <h3>What are you craving in {user.city}?</h3>
            <p>Ask in English or Hinglish. Genie checks every diet & allergen rule in server code.</p>
            <div className="quick-prompts">
              {QUICK_PROMPTS.map((q) => (
                <button key={q} className="prompt-chip" type="button" onClick={() => send(q)}>
                  {q}
                </button>
              ))}
            </div>
          </div>
        )}

        {messages.map((m) => (
          <div key={m.id} className={`msg-row ${m.role}`}>
            <div className="msg-bubble">
              <div className="msg-role">{m.role === "user" ? "You" : "Genie"}</div>
              <div className="msg-text">{m.content || (sending ? "..." : "")}</div>
              {m.role === "assistant" && <ToolTrace toolCalls={m.tool_calls} />}
            </div>
          </div>
        ))}
        <div ref={bottomRef} />
      </div>

      {error && <div className="alert error small">{error}</div>}
      {status && <div className="typing-status">{status}</div>}

      <form
        className="chat-input-row"
        onSubmit={(e) => {
          e.preventDefault();
          send();
        }}
      >
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Ask Genie... e.g. 'spicy veg under ₹300' or 'make it two'"
          disabled={sending}
        />
        <button
          className={`ghost-btn${listening ? " active" : ""}`}
          type="button"
          onClick={toggleVoiceInput}
          disabled={sending}
          title={listening ? "Stop listening" : "Speak your order"}
          style={{ whiteSpace: "nowrap" }}
        >
          {listening ? "⏹️ Listening..." : "🎙️ Speak"}
        </button>
        <button className="primary-btn send-btn" type="submit" disabled={sending || !input.trim()}>
          {sending ? "..." : "Send"}
        </button>
      </form>
    </div>
  );
}
