import { useEffect } from "react";
import { Field } from "../../components/Field";

export const PDF_PASSWORD_FIELD_ID = "upload-pdf-password";
const REMEMBER_HINT_ID = "upload-pdf-remember-hint";

export interface PdfPasswordValues {
  password: string;
  remember: boolean;
  showPassword: boolean;
  error?: string;
  // Each change after mount moves focus to the field and selects its text.
  focusToken: number;
}

interface PdfPasswordFieldsProps {
  accountName: string;
  values: PdfPasswordValues;
  disabled: boolean;
  onChange: (patch: Partial<PdfPasswordValues>) => void;
}

// The password for a locked bank PDF, with the show and remember choices. Shown only after an upload asks for it.
export function PdfPasswordFields({ accountName, values, disabled, onChange }: PdfPasswordFieldsProps) {
  const { focusToken } = values;
  useEffect(() => {
    if (focusToken === 0) {
      return;
    }
    const input = document.getElementById(PDF_PASSWORD_FIELD_ID);
    if (input instanceof HTMLInputElement) {
      input.focus();
      input.select();
    }
  }, [focusToken]);

  return (
    <>
      <Field
        id={PDF_PASSWORD_FIELD_ID}
        label="PDF password"
        type={values.showPassword ? "text" : "password"}
        value={values.password}
        hint="Banks often explain the password in the email that brought the statement."
        error={values.error}
        disabled={disabled}
        autoComplete="off"
        autoCapitalize="none"
        spellCheck={false}
        maxLength={128}
        onChange={(event) => onChange({ password: event.target.value })}
      />
      <label className="switch-row">
        Show password
        <input
          type="checkbox"
          role="switch"
          className="switch"
          checked={values.showPassword}
          disabled={disabled}
          onChange={(event) => onChange({ showPassword: event.target.checked })}
        />
      </label>
      <div>
        <label className="switch-row">
          {`Remember this password for ${accountName}`}
          <input
            type="checkbox"
            role="switch"
            className="switch"
            checked={values.remember}
            disabled={disabled}
            aria-describedby={REMEMBER_HINT_ID}
            onChange={(event) => onChange({ remember: event.target.checked })}
          />
        </label>
        <p id={REMEMBER_HINT_ID} className="field-hint">
          It is stored encrypted on your FinSight server and used for later statements of this account.
        </p>
      </div>
    </>
  );
}
