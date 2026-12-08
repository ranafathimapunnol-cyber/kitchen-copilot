"use client";

import { useState } from "react";

import { api } from "@/lib/api/client";
import { errorMessage } from "@/lib/payments";
import { ALERTS_API } from "@/lib/ops";
import Button from "@/components/ui/Button";
import { Field, TextArea } from "@/components/ui/Field";
import Modal from "@/components/ui/Modal";
import { useToast } from "@/components/ui/Toast";

/** Resolve or dismiss an alert, with an optional note for its history. */
export default function ResolveModal({ alert, onClose, onDone, dismiss = false }: { alert: { id: number; title: string }; onClose: () => void; onDone: () => void; dismiss?: boolean }) {
  const toast = useToast();
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function resolve() {
    setBusy(true);
    setError("");
    try {
      await api.post(`${ALERTS_API}/${alert.id}/${dismiss ? "dismiss" : "resolve"}`, { note: note.trim() || null });
      toast.success(dismiss ? "Alert dismissed." : "Alert resolved.");
      onDone();
      onClose();
    } catch (err: unknown) {
      setError(errorMessage(err, dismiss ? "Unable to dismiss the alert." : "Unable to resolve the alert."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open onClose={onClose} dismissible={!busy} title={dismiss ? "Dismiss alert" : "Resolve alert"} description={alert.title}
      footer={<><Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>
        <Button onClick={() => void resolve()} loading={busy}>{dismiss ? "Dismiss" : "Resolve"}</Button></>}>
      {error && <p className="mb-3 text-sm text-red-700">{error}</p>}
      {dismiss && <p className="mb-3 text-sm text-slate-600">Dismiss when this is not a problem right now. The same record will not alert again until its condition has cleared.</p>}
      <Field label={dismiss ? "Why is it dismissed?" : "What was done?"} hint="Optional. Saved with the alert history.">
        {({ id, describedBy }) => <TextArea id={id} aria-describedby={describedBy} rows={3} maxLength={1000} value={note}
          onChange={(e) => setNote(e.target.value)} data-autofocus />}
      </Field>
    </Modal>
  );
}
