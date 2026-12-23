"use client";
import { useState } from "react";
import { api } from "@/lib/api";
import { Confirm } from "./ui";

const CHOICES = {
  approve: { label: "Approve", title: "Approve this request?", bad: false },
  request_changes: { label: "Request changes", title: "Send this back for changes?", bad: false },
  reject: { label: "Reject", title: "Reject this request?", bad: true },
} as const;

/** ``version`` is the version on screen. The server refuses the decision if the record has moved on. */
export function Decision({ approvalId, version, done }: { approvalId: number; version: number; done: () => void }) {
  const [choice, setChoice] = useState<keyof typeof CHOICES>();
  return (
    <>
      {(Object.keys(CHOICES) as (keyof typeof CHOICES)[]).map((k) => (
        <button key={k} className={`btn ${k === "approve" ? "btn-main" : CHOICES[k].bad ? "btn-bad" : ""}`} onClick={() => setChoice(k)}>{CHOICES[k].label}</button>))}
      {choice && <Confirm {...CHOICES[choice]} reason={choice === "approve" ? "optional" : "required"} body={`Your decision covers version ${version} of this record.`}
        onClose={() => { setChoice(undefined); done(); }} run={(comment) => api(`/approvals/${approvalId}/decision`, { decision: choice, version, comment })} />}
    </>
  );
}
