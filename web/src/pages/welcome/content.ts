// The words of the home page. Every line must stay true of the shipped app: see README.md for features and limits.
export const SOURCE_URL = "https://github.com/kalyanreddy1009/finsight";

interface Point {
  title: string;
  text: string;
}

export const ALSO_INSIDE: readonly Point[] = [
  { title: "Accounts and net worth", text: "Savings, cash, wallets, cards and loans in one place, with your net worth month by month." },
  { title: "Investments", text: "Mutual funds, shares, deposits and provident fund, with gains and yearly return." },
  { title: "Shared expenses", text: "Split a bill with friends, see only your share, and record what they pay back." },
  { title: "Tax summary", text: "Spending that may count for a deduction, gathered by section for the financial year." },
  { title: "An assistant that stays home", text: "Ask about your own books. It is optional, and its model runs on your computer." },
  { title: "Encrypted backups", text: "Turn them on once and FinSight makes an encrypted copy every night." },
];

export const PRIVACY_POINTS: readonly Point[] = [
  { title: "No cloud account", text: "There is nothing to sign up for. The app and its data live on your computer." },
  { title: "No bank login", text: "You bring the statements. FinSight never asks for your bank password." },
  { title: "Locked to you", text: "Your own password opens the app, and the statement files it keeps are encrypted. Add disk encryption for the rest." },
  {
    title: "Sending is your choice",
    text: "One optional review can go to a cloud AI. It is off, uses monthly totals only, and asks you every time.",
  },
];

export const QUESTIONS: readonly Point[] = [
  {
    title: "Why is there a password if it runs on my computer?",
    text: "Because this is your money. The password keeps other people out of the app, here and on your phone. It is not an online account. It does not encrypt the database, so also turn on disk encryption such as BitLocker.",
  },
  {
    title: "Can FinSight move my money?",
    text: "No. It records, checks and plans. It has no connection to your bank and cannot pay anyone.",
  },
  {
    title: "Will it read my bank’s statement?",
    text: "It reads PDF statements of SBI, HDFC, ICICI and Axis savings accounts, and CSV files. The PDF readers were built with made-up statements, so compare your first import with the original.",
  },
  {
    title: "Does it need the internet?",
    text: "Not once it is installed. Only the optional cloud review sends anything.",
  },
  {
    title: "What if I forget my password?",
    text: "You can reset it on the computer that runs FinSight. The troubleshooting guide has the steps.",
  },
];
