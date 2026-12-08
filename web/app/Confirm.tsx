"use client";

import { useState } from "react";

/** Asks "are you sure?" on the page itself: some browsers (the one inside Claude) silently cancel pop-up questions. */
export default function Confirm({ label, question, onYes, disabled }: { label: string; question: string; onYes: () => void; disabled?: boolean }) {
  const [asking, setAsking] = useState(false);
  if (!asking) return <button type="button" disabled={disabled} onClick={() => setAsking(true)}>{label}</button>;
  return (
    <span className="box" role="group" aria-label={label} style={{ display: "inline-block" }}>
      <span role="status">{question}</span>{" "}
      <button type="button" className="primary" disabled={disabled} onClick={() => { setAsking(false); onYes(); }}>Yes, continue</button>{" "}
      <button type="button" onClick={() => setAsking(false)}>Cancel</button>
    </span>
  );
}
