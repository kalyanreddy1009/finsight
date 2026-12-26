// Bank descriptors arrive in ALL CAPS ("ZOMATO BLR IN"). displayName turns them into a readable name for display only.
// The result is never sent back to the API and never used for search.

const ACRONYMS: ReadonlySet<string> = new Set(["LIC", "SBI", "HDFC", "ICICI", "UPI", "ATM", "EMI", "NEFT", "IMPS", "GST"]);
// Lower-case when they sit inside a name ("LIC of India").
const FUNCTION_WORDS: ReadonlySet<string> = new Set(["OF", "AND", "THE", "FOR"]);
const COUNTRY_CODE = "IN";
const LOCATION_CODE = /^[A-Z]{3}$/;
const SHORT_WORD_MAX_LETTERS = 3;
const SHORT_TOKEN_MAX_LETTERS = 2;
const VOWELS = /[AEIOU]/;
const WORD_START = /(^|[-/.])([a-z])/g;
// "NETFLIX.COM", "BOOKING.CO.IN": the name is titled, the domain ending is lower case.
const WEB_DOMAIN = /^([A-Z0-9-]+)((?:\.(?:COM|IN|NET|ORG|IO|CO))+)$/;

function lettersOnly(token: string): string {
  return token.replace(/[^A-Za-z]/g, "");
}

function isAllCaps(text: string): boolean {
  return /[A-Za-z]/.test(text) && text === text.toUpperCase();
}

// "ZOMATO BLR IN" -> "ZOMATO"; "SRI LAKSHMI TIFFIN ROOMS IN" -> "SRI LAKSHMI TIFFIN ROOMS".
function stripLocation(tokens: string[]): string[] {
  const last = tokens[tokens.length - 1];
  if (last !== COUNTRY_CODE || tokens.length < 2) {
    return tokens;
  }
  const code = tokens[tokens.length - 2] ?? "";
  if (tokens.length >= 3 && LOCATION_CODE.test(code) && !ACRONYMS.has(code)) {
    return tokens.slice(0, -2);
  }
  return tokens.slice(0, -1);
}

function titleCase(token: string): string {
  return token.toLowerCase().replace(WORD_START, (_match, boundary: string, letter: string) => boundary + letter.toUpperCase());
}

function convertToken(token: string, index: number): string {
  const domain = WEB_DOMAIN.exec(token);
  if (domain !== null) {
    return titleCase(domain[1] ?? "") + (domain[2] ?? "").toLowerCase();
  }
  const letters = lettersOnly(token);
  if (letters === "") {
    return token;
  }
  if (index > 0 && FUNCTION_WORDS.has(letters)) {
    return letters.toLowerCase();
  }
  if (ACRONYMS.has(letters) || letters.length <= SHORT_TOKEN_MAX_LETTERS) {
    return token;
  }
  if (letters.length <= SHORT_WORD_MAX_LETTERS && !VOWELS.test(letters)) {
    return token;
  }
  return titleCase(token);
}

export function displayName(raw: string): string {
  const trimmed = raw.trim();
  if (!isAllCaps(trimmed)) {
    return trimmed;
  }
  const tokens = stripLocation(trimmed.split(/\s+/));
  return tokens.map(convertToken).join(" ");
}
