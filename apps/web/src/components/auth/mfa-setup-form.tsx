"use client";

import React, { useEffect, useState } from "react";
import { apiRequest, ApiClientError } from "@/lib/api-client";
import { Button, Input } from "@/components/ui/primitives";

interface MfaSetup {
  secret: string;
  provisioning_uri: string;
}

interface MfaSetupFormProps {
  token: string;
  tenantId: string | null;
  onCompleted: () => void;
}

export function MfaSetupForm({ token, tenantId, onCompleted }: MfaSetupFormProps) {
  const [setup, setSetup] = useState<MfaSetup | null>(null);
  const [code, setCode] = useState("");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const toMessage = (err: unknown) =>
    err instanceof ApiClientError ? err.message : "No se pudo conectar con la API.";

  useEffect(() => {
    apiRequest<MfaSetup>("/auth/mfa/setup", { method: "POST", token, tenantId })
      .then(setSetup)
      .catch((err) => setErrorMsg(toMessage(err)));
  }, [token, tenantId]);

  const onSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    setSubmitting(true);
    try {
      await apiRequest("/auth/mfa/confirm", { method: "POST", token, tenantId, body: { code } });
      onCompleted();
    } catch (err) {
      setErrorMsg(toMessage(err));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <form onSubmit={onSubmit} className="space-y-4">
      <p className="text-xs text-slate-600">
        Su cuenta requiere MFA. Agregue esta clave en su aplicación autenticadora e ingrese el
        código generado.
      </p>
      {errorMsg && (
        <p role="alert" className="text-xs text-red-600">
          {errorMsg}
        </p>
      )}
      <code data-testid="mfa-secret" className="block break-all rounded-lg bg-slate-100 p-3 text-sm">
        {setup?.secret ?? "Generando..."}
      </code>
      <div>
        <label htmlFor="mfa-setup-code" className="mb-1 block text-xs font-medium text-slate-700">
          Código MFA
        </label>
        <Input
          id="mfa-setup-code"
          inputMode="numeric"
          maxLength={6}
          value={code}
          onChange={(e) => setCode(e.target.value)}
          placeholder="000000"
        />
      </div>
      <Button type="submit" disabled={submitting || !setup} className="w-full">
        {submitting ? "Activando..." : "Activar MFA"}
      </Button>
    </form>
  );
}
