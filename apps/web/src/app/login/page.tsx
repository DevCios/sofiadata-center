"use client";

import React, { useState } from "react";
import { useRouter } from "next/navigation";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { ShieldCheck } from "lucide-react";
import { apiRequest, ApiClientError } from "@/lib/api-client";
import { useAppContext } from "@/lib/providers";
import type { TokenResponse } from "@/lib/types";
import { Button, Input } from "@/components/ui/primitives";
import { MfaSetupForm } from "@/components/auth/mfa-setup-form";

const loginSchema = z.object({
  email: z.string().email("Ingrese un correo electrónico válido."),
  password: z.string().min(1, "La contraseña es requerida."),
});

type LoginFormValues = z.infer<typeof loginSchema>;

export default function LoginPage() {
  const router = useRouter();
  const { branding, setSession } = useAppContext();
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [mfaChallengeToken, setMfaChallengeToken] = useState<string | null>(null);
  const [mfaCode, setMfaCode] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [enrollment, setEnrollment] = useState<TokenResponse | null>(null);
  const [useRecoveryCode, setUseRecoveryCode] = useState(false);

  const {
    register,
    handleSubmit,
    formState: { errors },
  } = useForm<LoginFormValues>({
    resolver: zodResolver(loginSchema),
  });

  const onSubmitLogin = async (values: LoginFormValues) => {
    setErrorMsg(null);
    setSubmitting(true);
    try {
      const resp = await apiRequest<TokenResponse>("/auth/login", {
        method: "POST",
        body: values,
      });
      if (resp.mfa_required_challenge && resp.mfa_challenge_token) {
        setMfaChallengeToken(resp.mfa_challenge_token);
        return;
      }
      if (resp.mfa_setup_required) {
        setEnrollment(resp);
        return;
      }
      if (resp.access_token && resp.user) {
        setSession(resp.access_token, resp.user);
        router.push("/");
      }
    } catch (err) {
      setErrorMsg(err instanceof ApiClientError ? err.message : "No se pudo conectar con la API.");
    } finally {
      setSubmitting(false);
    }
  };

  const onSubmitMfa = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!mfaChallengeToken) return;
    setErrorMsg(null);
    setSubmitting(true);
    try {
      const resp = await apiRequest<TokenResponse>("/auth/mfa/verify", {
        method: "POST",
        body: { mfa_challenge_token: mfaChallengeToken, code: mfaCode },
      });
      if (resp.mfa_recovery_used && resp.access_token) {
        // Signed in with a recovery code: offer to enrol a new authenticator.
        setEnrollment(resp);
        return;
      }
      if (resp.access_token && resp.user) {
        setSession(resp.access_token, resp.user);
        router.push("/");
      }
    } catch (err) {
      setErrorMsg(err instanceof ApiClientError ? err.message : "Error validando MFA.");
    } finally {
      setSubmitting(false);
    }
  };

  const completeEnrollment = () => {
    if (!enrollment?.access_token || !enrollment.user) return;
    setSession(enrollment.access_token, { ...enrollment.user, is_mfa_enabled: true });
    router.push("/");
  };

  const recoveryNotice = enrollment?.mfa_recovery_used
    ? `Entró con un código de recuperación (le quedan ${enrollment.recovery_codes_remaining ?? 0}). ` +
      "Configure ahora un nuevo autenticador; los códigos anteriores dejarán de valer."
    : undefined;

  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-950 px-4">
      <div className="w-full max-w-md rounded-2xl border border-slate-800 bg-white p-8 shadow-2xl">
        <div className="mb-6 flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-slate-900 text-sm font-bold text-white">
            {branding.logo_mark}
          </div>
          <div>
            <h1 className="text-lg font-semibold text-slate-900">{branding.console_title}</h1>
            <p className="text-xs text-slate-500">{branding.tagline}</p>
          </div>
        </div>

        {errorMsg && (
          <div
            role="alert"
            className="mb-4 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700"
          >
            {errorMsg}
          </div>
        )}

        {enrollment?.access_token ? (
          <MfaSetupForm
            token={enrollment.access_token}
            tenantId={enrollment.user?.memberships.find((m) => m.tenant_id)?.tenant_id ?? null}
            onCompleted={completeEnrollment}
            notice={recoveryNotice}
            onSkip={enrollment.mfa_recovery_used ? completeEnrollment : undefined}
          />
        ) : !mfaChallengeToken ? (
          <form onSubmit={handleSubmit(onSubmitLogin)} className="space-y-4">
            <div>
              <label htmlFor="email" className="mb-1 block text-xs font-medium text-slate-700">
                Correo corporativo
              </label>
              <Input id="email" type="email" autoComplete="email" {...register("email")} />
              {errors.email && <p className="mt-1 text-xs text-red-600">{errors.email.message}</p>}
            </div>

            <div>
              <label htmlFor="password" className="mb-1 block text-xs font-medium text-slate-700">
                Contraseña
              </label>
              <Input
                id="password"
                type="password"
                autoComplete="current-password"
                {...register("password")}
              />
              {errors.password && (
                <p className="mt-1 text-xs text-red-600">{errors.password.message}</p>
              )}
            </div>

            <Button type="submit" disabled={submitting} className="w-full">
              {submitting ? "Verificando..." : "Iniciar sesión"}
            </Button>
          </form>
        ) : (
          <form onSubmit={onSubmitMfa} className="space-y-4">
            <div className="flex items-center gap-2 rounded-lg bg-blue-50 p-3 text-xs text-blue-800">
              <ShieldCheck className="h-4 w-4 shrink-0" />
              <span>
                {useRecoveryCode
                  ? "Ingrese uno de sus códigos de recuperación (formato XXXXXX-XXXXXX)."
                  : "Ingrese el código TOTP de 6 dígitos de su autenticador."}
              </span>
            </div>
            <div>
              <label htmlFor="mfa-code" className="mb-1 block text-xs font-medium text-slate-700">
                Código MFA
              </label>
              <Input
                id="mfa-code"
                inputMode={useRecoveryCode ? "text" : "numeric"}
                autoComplete="one-time-code"
                maxLength={useRecoveryCode ? 13 : 6}
                value={mfaCode}
                onChange={(e) => setMfaCode(e.target.value)}
                placeholder={useRecoveryCode ? "XXXXXX-XXXXXX" : "000000"}
              />
            </div>
            <Button type="submit" disabled={submitting} className="w-full">
              {submitting ? "Validando MFA..." : "Verificar código"}
            </Button>
            <button
              type="button"
              onClick={() => {
                setUseRecoveryCode((v) => !v);
                setMfaCode("");
              }}
              className="w-full text-center text-xs text-slate-500 underline hover:text-slate-700"
            >
              {useRecoveryCode ? "Usar el código de mi autenticador" : "¿Perdió su autenticador? Use un código de recuperación"}
            </button>
          </form>
        )}
      </div>
    </main>
  );
}
