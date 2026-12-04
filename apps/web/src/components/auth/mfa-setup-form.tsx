"use client";

import React, { useEffect, useRef, useState } from "react";
import { QRCodeSVG } from "qrcode.react";
import { apiRequest, ApiClientError } from "@/lib/api-client";
import { Button, Input } from "@/components/ui/primitives";

interface MfaSetup {
  secret: string;
  provisioning_uri: string;
}

interface MfaConfirm {
  is_mfa_enabled: boolean;
  recovery_codes: string[];
}

interface MfaSetupFormProps {
  token: string;
  tenantId: string | null;
  onCompleted: () => void;
  /** Optional message shown above the QR code (e.g. after a recovery-code sign-in). */
  notice?: string;
  /** When set, the user may postpone enrolment. */
  onSkip?: () => void;
}

export function MfaSetupForm({ token, tenantId, onCompleted, notice, onSkip }: MfaSetupFormProps) {
  const [setup, setSetup] = useState<MfaSetup | null>(null);
  const [code, setCode] = useState("");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [recoveryCodes, setRecoveryCodes] = useState<string[] | null>(null);
  const [copied, setCopied] = useState(false);
  // Each setup call revokes the previous secret, so request it only once
  // (React Strict Mode runs effects twice in development).
  const setupRequested = useRef(false);

  const toMessage = (err: unknown) =>
    err instanceof ApiClientError ? err.message : "No se pudo conectar con la API.";

  useEffect(() => {
    if (setupRequested.current) return;
    setupRequested.current = true;
    apiRequest<MfaSetup>("/auth/mfa/setup", { method: "POST", token, tenantId })
      .then(setSetup)
      .catch((err) => setErrorMsg(toMessage(err)));
  }, [token, tenantId]);

  const onSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    setSubmitting(true);
    try {
      const result = await apiRequest<MfaConfirm>("/auth/mfa/confirm", {
        method: "POST",
        token,
        tenantId,
        body: { code },
      });
      setRecoveryCodes(result.recovery_codes);
    } catch (err) {
      setErrorMsg(toMessage(err));
    } finally {
      setSubmitting(false);
    }
  };

  const copyCodes = async () => {
    if (!recoveryCodes) return;
    try {
      await navigator.clipboard.writeText(recoveryCodes.join("\n"));
      setCopied(true);
    } catch {
      setErrorMsg("No se pudieron copiar los códigos; anótelos manualmente.");
    }
  };

  if (recoveryCodes) {
    return (
      <div className="space-y-4">
        <p className="text-sm font-semibold text-emerald-700">MFA activado.</p>
        <p className="text-xs text-slate-600">
          Guarde estos códigos de recuperación en un lugar seguro. Cada uno permite entrar una sola
          vez si pierde su aplicación autenticadora. No se volverán a mostrar.
        </p>
        {errorMsg && (
          <p role="alert" className="text-xs text-red-600">
            {errorMsg}
          </p>
        )}
        <ul
          data-testid="mfa-recovery-codes"
          className="grid grid-cols-2 gap-2 rounded-lg bg-slate-100 p-3 font-mono text-sm"
        >
          {recoveryCodes.map((rc) => (
            <li key={rc}>{rc}</li>
          ))}
        </ul>
        <div className="flex gap-2">
          <Button type="button" variant="secondary" onClick={copyCodes} className="flex-1">
            {copied ? "Copiados" : "Copiar códigos"}
          </Button>
          <Button type="button" onClick={onCompleted} className="flex-1">
            Ya los guardé, continuar
          </Button>
        </div>
      </div>
    );
  }

  return (
    <form onSubmit={onSubmit} className="space-y-4">
      {notice && (
        <p role="status" className="rounded-lg bg-amber-50 p-3 text-xs text-amber-800">
          {notice}
        </p>
      )}
      <p className="text-xs text-slate-600">
        {notice
          ? "Escanee el código QR con su nueva aplicación autenticadora e ingrese el código generado."
          : "Su cuenta requiere MFA. Escanee el código QR con su aplicación autenticadora e ingrese el código generado."}
      </p>
      {errorMsg && (
        <p role="alert" className="text-xs text-red-600">
          {errorMsg}
        </p>
      )}
      <div className="flex justify-center rounded-lg bg-white p-3">
        {setup ? (
          <QRCodeSVG
            value={setup.provisioning_uri}
            size={176}
            marginSize={2}
            title="Código QR para la aplicación autenticadora"
          />
        ) : (
          <p className="py-16 text-sm text-slate-500">Generando...</p>
        )}
      </div>
      <details className="text-xs text-slate-600">
        <summary className="cursor-pointer">¿No puede escanear? Ingrese la clave manualmente</summary>
        <code data-testid="mfa-secret" className="mt-2 block break-all rounded-lg bg-slate-100 p-3 text-sm">
          {setup?.secret ?? "Generando..."}
        </code>
      </details>
      <div>
        <label htmlFor="mfa-setup-code" className="mb-1 block text-xs font-medium text-slate-700">
          Código MFA
        </label>
        <Input
          id="mfa-setup-code"
          inputMode="numeric"
          autoComplete="one-time-code"
          maxLength={6}
          value={code}
          onChange={(e) => setCode(e.target.value)}
          placeholder="000000"
        />
      </div>
      <Button type="submit" disabled={submitting || !setup} className="w-full">
        {submitting ? "Activando..." : "Activar MFA"}
      </Button>
      {onSkip && (
        <Button type="button" variant="ghost" onClick={onSkip} className="w-full">
          Más tarde
        </Button>
      )}
    </form>
  );
}
