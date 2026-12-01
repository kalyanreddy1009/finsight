import type { ButtonHTMLAttributes } from "react";

export type ButtonVariant = "primary" | "secondary" | "plain" | "destructive" | "destructive-primary";

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
}

// One primary (accent-filled) button per view. "plain" is the quiet text button; "destructive" is quiet and red;
// "destructive-primary" is the red fill for a confirming step. Press feedback is CSS :active (scale 0.98, 100ms).
export function Button({ variant = "secondary", className, type = "button", ...rest }: ButtonProps) {
  const classes = ["btn", `btn-${variant}`, className].filter(Boolean).join(" ");
  return <button type={type} className={classes} {...rest} />;
}
