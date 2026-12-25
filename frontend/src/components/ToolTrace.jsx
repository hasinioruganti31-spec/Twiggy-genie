import React, { useState } from "react";

export default function ToolTrace({ toolCalls }) {
  const [openIdx, setOpenIdx] = useState(null);
  if (!toolCalls || toolCalls.length === 0) return null;

  return (
    <div className="tool-trace">
      <div className="tool-trace-title">MCP Tool Calls ({toolCalls.length})</div>
      {toolCalls.map((tc, idx) => {
        const isOpen = openIdx === idx;
        return (
          <div key={idx} className={`tool-step ${tc.error ? "is-error" : "is-ok"}`}>
            <button
              type="button"
              className="tool-step-header"
              onClick={() => setOpenIdx(isOpen ? null : idx)}
            >
              <span className={`tool-badge ${tc.error ? "err" : "ok"}`}>
                {tc.error ? tc.code || "BLOCKED" : "OK"}
              </span>
              <code className="tool-name">{tc.tool}</code>
              <span className="tool-ms">{tc.latency_ms ?? 0}ms</span>
              <span className="tool-chev">{isOpen ? "▲" : "▼"}</span>
            </button>
            {isOpen && (
              <div className="tool-step-body">
                <div className="tool-label">Arguments</div>
                <pre>{JSON.stringify(tc.args || {}, null, 2)}</pre>
                <div className="tool-label">Result</div>
                <pre>{JSON.stringify(tc.result || {}, null, 2)}</pre>
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
