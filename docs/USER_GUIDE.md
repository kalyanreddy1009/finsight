# FinSight user guide

This guide explains each screen and what every action does. It describes the web app as it is built today.
Amounts are in Indian rupees (₹). Where a label appears on screen, it is shown in bold type.

## Contents

- [A tour of the screen](#a-tour-of-the-screen)
- [First sign-in and signing in](#first-sign-in-and-signing-in)
- [Home](#home)
- [Transactions](#transactions)
- [Accounts](#accounts)
- [Importing statements](#importing-statements)
- [Investments](#investments)
- [Plan](#plan)
- [Assistant](#assistant)
- [Privacy and devices](#privacy-and-devices)
- [Keyboard use and accessibility](#keyboard-use-and-accessibility)
- [Limits](#limits)

## A tour of the screen

The first thing you see is the home page, which explains what FinSight does. Choose **Set up FinSight** the first time, or
**Sign in** after that. Once you are signed in, the same address opens the app. The home page stays at `/welcome`.

![The home page](media/welcome.webp)

FinSight has a password even though it runs on your own computer: it keeps other people out of
the app, on the computer and on your phone. It is not an online account. It does not encrypt the database, so also turn
on disk encryption such as BitLocker.

![The first-run setup screen](media/setup.webp)

FinSight has five tabs: **Home**, **Transactions**, **Accounts**, **Plan** and **Assistant**. Each tab is a page.
Tabs only move you between pages. They never change your data.

On a desktop, the tabs run down the left side. The brand is at the top, and the **Privacy** link and
**Sign out** sit at the bottom of that column.

On a phone, the layout is one column. The same five tabs appear at the top, and **Privacy** and **Sign out**
are at the bottom of the header. Most pages scroll as one long list.

![Home on a phone](media/home-phone.webp)

![Five phone screens](media/phone.webp)

**Privacy** is a link, not a sixth tab. Sign-out is not a page. It is a button that ends the session in this browser.

![Home on a desktop](media/home.webp)

## First sign-in and signing in

### First run

The first time you open FinSight, the server has no owner yet, so the **Set up FinSight** screen appears.

1. Enter a **Password**. It must be at least 12 characters and no more than 256.
2. Enter the same password in **Confirm password**.
3. Enter a **Device name**. This is the name you will see in the list of signed-in devices.
4. Enter the **Setup code**. This is the value of `FINSIGHT_SETUP_TOKEN` on the server. See the README for the variable.
5. Choose **Finish setup**.

Setup works only once. After the owner exists, the setup screen is not used again.

The app shows these messages on the setup screen:

- "Use at least 12 characters." and "Use 256 characters or fewer."
- "The passwords do not match."
- "Enter a name for this browser."
- "Enter the setup code from the server configuration."

### Signing in

Later visits show the **Sign in to FinSight** screen. Enter your password and choose **Sign in**. The button reads
**Signing in…** while it works. If the password is empty, the app says "Enter your password."

You can sign in from any browser. Each browser becomes a separate signed-in device. You can see and sign out
those devices on the [Privacy and devices](#privacy-and-devices) page.

To leave FinSight in this browser, choose **Sign out** at the bottom of the header. If the server cannot be reached,
the app says that the device is signed out here, and that you should sign in and sign out again to end the session.

## Home

![Home page](media/home.webp)

Home is the first screen. It shows what you can safely spend, what is due soon, and how this month is going. The
page title is **Home**, and the date appears beside it.

Home shows these parts, from top to bottom.

### Review and reminder rows

- transactions to review: appears when some transactions are waiting for you. Choosing it opens
  Transactions with the review filter on. The count uses the word "transaction" or "transactions".
- bills overdue and bills due in the next 7 days: these rows appear when a bill is late or due soon.
  Choosing one opens Plan.

### Month runway

The large figure is your safe daily spending. Under it is the total you can spend until the end of the month.

- With money to spare, the headline reads **a day**, and the line below it reads "safe until" the last day of the month.
- If bills and card dues are more than your cash, the headline reads **short this month**. The line below says
  "Bills and card dues are more than your cash."

Below the headline is one column for each day left in the month. Today's column is lit. Bills appear as markers on
their due dates. Move between days with the arrow keys, **Home** and **End**. Each day says whether it has bills and
how much they add up to. A day with no bills reads "no bills".

### How safe to spend is worked out

The safe-to-spend figure comes from the server (`backend/app/finance/safe_to_spend.py`). The steps are:

1. **Cash** is the total of your active bank savings, bank current, cash and wallet accounts.
2. Card dues is what you owe on your active credit cards, as a positive amount.
3. **Bills** is the total of your mandatory bills due in the next 30 days, counting today.
4. **Goals** is the amount set aside for your active goals.
5. Net money is cash minus card dues, minus bills, minus goals.
6. If net money is below zero, you are short by that amount. If it is zero or more, that is your safe to spend.
7. The daily figure is safe to spend divided by the days left in the month, counting today. Any part of a rupee is dropped.

Bills that are not mandatory do not reduce the figure. Loan and investment accounts are not counted as cash.

Worked example with made-up numbers. Today is 22 March, so 10 days are left in the month, counting today.

| Step | Amount |
|---|---|
| Cash in bank accounts | ₹1,00,000 |
| Card dues | − ₹20,000 |
| Mandatory bills in the next 30 days | − ₹15,000 |
| Amount set aside for goals | − ₹10,000 |
| Safe to spend | ₹55,000 |
| Days left, including today | 10 |
| Daily figure (₹55,000 ÷ 10) | ₹5,500 a day |

The screen shows "₹5,500 a day" and "₹55,000 safe until" the last day of the month. If the card dues were ₹90,000 instead,
net money would be ₹1,00,000 − ₹90,000 − ₹15,000 − ₹10,000 = −₹15,000, and the headline would read
**short this month** with ₹15,000.

### Coming up

**Coming up** lists the next bills, starting with any overdue ones. The section shows up to five rows. For each bill it
shows the due date, the merchant name, and a caption:

- "Overdue by 3 days" (or "1 day"), for bills that are late.
- "Today", "Tomorrow", or "In 4 days", for bills still to come.

A bill due in three days or fewer is marked as due soon. If nothing is due in the next seven days, the section says
"No bills in the next 7 days." The link **All bills** opens Plan. When there are more than five, it reads "All bills (3 more)".

### This month

**This month** shows three figures, each with a line of context.

- **Spent this month**: a share of income, for example "42% of income". With no spending yet it says "Nothing yet".
  With no income it says "No income to compare with".
- **Income this month**: "Saved ₹…" when income is more than spending, "Overspent ₹…" when it is less, and "Nothing saved yet" when they are equal.
- **Net worth**: everything you own less everything you owe. The caption says so.

### Where it went

**Where it went** lists your spending by category for the month, largest first. With no spending it says "No spending yet this month."
Spending on uncategorized transactions is not included in the split until you categorize it.

Under the list, **Essential and optional** shows the same spending split into essential and optional parts. Categories
are marked essential or optional on the Plan page. Uncategorized spending is shown separately with the caption
"Sort uncategorized spending into categories to include it."

### Six months

**Six months** is a chart of income and spending for the last six months. Hover or focus a month to see its totals.
A table with the same numbers is also in the page for screen readers.

### Highlights

**Highlights** are rule-based notes. They do not use AI. The page shows up to six, with warnings first.
When nothing stands out, it says "Nothing stands out yet. Highlights appear once there is a month of spending to look at."
These are the kinds of highlight the app can write:

- Your biggest category: "<name> is your biggest spend".
- Spending up from last month: at least 25% and at least ₹500 more than the same days last month. The line is marked as a heads up.
- Spending down: at least 25% and at least ₹500 less than the same days last month.
- A category up from last month, by the same rule.
- A budget over its limit, or close to it. For a category, "close to its limit" starts at its alert level. For the
  monthly total it starts at 90%.
- A bill due in the next 7 days.

Highlights appear only when the data supports them. Some highlights carry the words "Heads up" for screen readers.

## Transactions

![Transactions page](media/transactions.webp)

Transactions is the full list of every money movement. The page header reads **Transactions**. The main action is
**Add expense**.

### Adding a transaction

Choose **Add expense** to open the **New transaction** dialog. The dialog has an **Entry type** switch with three choices:

- **Expense**: money leaves one account. You choose the **Account** and a **Category**.
- **Income**: money comes into one account. You choose the **Account** and an income **Category**.
- **Transfer**: money moves between two of your accounts. You choose **From account** and **To account**.
  They must be different. Transfers have no category.

![Add transaction dialog](media/add-transaction.webp)

Fields you fill in:

- **Amount (₹)**: rupees, for example 450 or 1,250.50. Anything else gives "Enter the amount in rupees, for example 450 or 1,250.50."
- **Date**: defaults to today. A date is required.
- **Description (optional)**: a note for the transaction.
- **Split with friends**: available for expenses only. See below.

The submit button reads **Add expense**, Add income or Add transfer, and shows **Adding…** while it saves.
**Cancel** closes the dialog without saving.

Other messages you may see:

- "Choose the account the money leaves." and "Choose the account the money goes to."
- "Choose two different accounts."
- "Choose an account." and "Choose a category."
- "Choose a date."

If the same entry was already sent with different details, the app says it "may be saved" and asks you to check your transactions before trying again.

A refund is recorded from the purchase it belongs to. See [Recording a refund](#recording-a-refund).

### Splits and settling

An expense can be shared with other people. In the expense form, choose **Add person** under **Split with friends**.
For each person, enter a name and what they owe you. The rest of the amount is your share. The form says:

- "Optional. Enter what each person owes you. The rest is your share."
- "Enter a name for each person you split with." and "Enter what each person owes, in rupees."

You can remove a person with **Remove** while they have not paid anything back. Once someone has paid back part of their share,
the line reads "Paid back ₹…", and the person cannot be removed.

To record a repayment, go to **Accounts**, find **Owed to you**, and choose **Record repayment** on the person's row.
See [Accounts](#accounts).

### Search and filters

The toolbar above the list has:

- **Search**, with the placeholder "Search transactions". It searches descriptions.
- **Account**, with the choice **All accounts**.
- **Category**, with the choice **All categories**.
- **Needs review**: a checkbox that shows only transactions waiting for review.

When filters are on and nothing matches, the list says "No transactions match these filters." **Clear filters** resets them.
With no transactions at all, the list says "No transactions yet" and offers **Add expense**.

The list loads a page at a time. Choose **Load more** at the bottom to see older items. While it loads, the button reads **Loading…**.
Rows are grouped by date. Above the list, a summary line shows totals for the rows shown.

Each row shows the description, the category or the accounts it moved between, and the amount. Some rows carry a status:

- **Needs review**: the row still needs a decision.
- **Provisional**: the row is not final yet.
- **Approved**: the row is accepted.
- **Reversed**: the row was reversed.

Income and refunds are shown as money in. Expenses and card payments are shown as money out.

### Viewing and editing a transaction

Choose a row to open the **Transaction** dialog. It shows these facts:

- **Date**, **Description**, **Original description**, **Amount**, **Direction** ("Money in" or "Money out").
- **Account**, and **Other account** for transfers.
- **Type**, **Status**, and **Verified** ("Yes" or "No").
- **Your share**, for split expenses.
- **Statement**, a link to the statement review the row came from, when it was imported.

Under **Edit** you can change:

- **Category**. Choose "No category" to clear it.
- **Tax section**. Choose **None** or one of 80C, 80D, 80CCD, HRA, 24B, LTCG, STCG. Expenses with a section feed the tax summary on Plan.
- **Notes**.

Choose **Save changes** to save. The button shows **Saving…** while it works. If someone else changed the same transaction in the meantime,
the form says so and offers **Reload**. Splits of an expense can be edited in the same form. Someone who has paid something back cannot be removed.

### Recording a refund

When a shop gives money back, open the original expense and choose **Record refund**. The refund lowers the spending of
the same category and is linked to the purchase. Fill in:

- **Refund amount (₹)**: starts as everything that can still be refunded. Enter less for a partial refund. For a split
  expense, only your share can be refunded.
- **Date received**: the purchase date or later.
- **Refunded to**: the account the money came back to.
- **Provisional until my statement arrives**: on by default. When the bank statement shows the same amount in the same
  account within 3 days, that row confirms the refund instead of adding it twice. Turn it off if the money will not
  appear in a statement you import. Cash accounts do not have this switch.

Choose **Save refund**. The expense then shows "Refunded so far", and the list shows a new row labelled **Refund**.
Reverse the refund before you change the category or the people of that expense, or reverse the expense itself.

Money back that is already in your list as income, because you imported the statement first, is not a refund yet. Reverse
that income row, then record the refund on the purchase with the provisional switch off.

### Reversing a transaction

Choose **Reverse transaction** at the bottom of the dialog. The panel asks: "Reverse this transaction? This posts an opposite entry and cannot be undone."

- **Post reversal** posts the reversal. The button shows **Posting…** while it works.
- **Keep transaction** closes the question and changes nothing.

Once a transaction is reversed, its status is **Reversed**, and the dialog says it "can no longer be changed".

The reversal has the date of the transaction it cancels, so an old mistake leaves the figures of its own month and this
month's spending stays the same.

### Why nothing is deleted

FinSight does not delete transactions. Every money movement is a journal entry in a double-entry ledger, and posted
entries cannot be edited. A mistake is fixed by reversing it, which posts an opposite entry. The original stays in the
history, so the totals always add up and you can see what happened.

### Names to review

When a statement name is not yet linked to a merchant, the page shows **Merchants to review**. The note says that
statement names often differ from brand names. Choose **Name merchant** to open the **Name merchant** dialog, enter a **Merchant name**,
and choose **Save**. Then FinSight recognises that name on later statements. Messages include "Every merchant is recognised." and "This statement name is already linked to another merchant."

## Accounts

![Accounts page](media/accounts.webp)

Accounts holds everything you own or owe, the net worth history, and your statements. The header reads **Accounts**,
with **Add account** as its main action.

### Account types

Accounts are grouped under these titles:

- **Bank & cash**: Savings account, Current account, Cash, Wallet.
- **Cards**: Credit card.
- **Loans**: Home loan, Vehicle loan, Personal loan.
- **Investments & other**: Demat account, Mutual funds, Fixed deposit, PF/EPF/PPF, Physical asset.

Bank, cash and wallet accounts count as cash on Home. Credit cards and loans are amounts you owe.
Investment accounts are shown on this page, but they are not part of the safe-to-spend figure.

### Adding an account

Choose **Add account** to open the **Add account** dialog. Fill in:

- **Account name**, and an optional **Institution**, such as the bank.
- **Account type**, from the list above.
- For a credit card: **Credit limit** in rupees (optional), **Billing day** and **Due day**, each a day from 1 to 31.
- **Amount currently owed** for loans and cards, or **Opening balance** for other accounts. Leave it blank if there is no balance yet.
- **Opening date**. It is required when a balance is entered: "Enter the date this balance is as of."

Errors include "Enter a name for this account.", "Enter a day from 1 to 31.", and "Enter the limit in rupees, such as 50000."
Choose **Add account** to save. The button shows **Adding…** while it works.

### Editing, closing and reopening

Each account row has a **More actions for <account name>** button with these choices:

- **Edit** opens the **Edit account** dialog. You can change the name, the institution, the **Account type**, and for
  cards, the limit and days. For a bank account you can also set **Last four digits**, which matches your statements.
  The opening balance is **Opening balance**, or **Amount currently owed** for a loan, with an **Opening date**.
  **Save changes** saves them.
  - The type changes only within its family: asset types among themselves, loans among themselves. A credit card's
    type cannot be changed.
  - A bank account that has imported statements cannot change to another type. An account that a card's EMI is
    linked to cannot change type at all. An account with holdings must stay an investment account.
  - **Last four digits** cannot change once an imported statement has set the account's number, and another open
    account of the same bank cannot have the same number.
  - The opening balance is locked once an imported statement sets it, and while the account is closed. The dialog says
    which. When you change it, FinSight reverses the old opening entry and posts a new one, so the history stays.
- **Close account** opens the **Close account** dialog. Only an account with a balance of ₹0.00 can be closed. An
  investment account with holdings that still have value cannot be closed: sell or delete them first. A closed account
  moves into the **Closed** group.
- **Reopen account** brings a closed account back.

Closing an account also removes its saved PDF password, as the README describes.

### Cards and utilisation

A credit card with a credit limit shows a bar and a line such as "42% of ₹50,000 limit". The bar turns to a warning
colour at 30% and to a stronger colour at 75%.

A card you owe money on also shows its next payment, such as "Payment due 5 Jan · in 3 days". The line is highlighted
when the payment is due within three days. It is calculated from the due day and the billing day.

### Net worth

**Net worth** shows your net worth at each month-end for the last 12 months. The headline is the current figure,
with the change since the end of last month, such as "Up ₹12,000 since the end of October". With one month of data,
it says "History starts this month". A table under the chart lists **You own**, **You owe** and **Net worth** for each month.

### Owed to you

**Owed to you** lists people who owe you from split expenses. Each row shows the person, the description, the date,
and the amount still **outstanding**. Choose **Record repayment** to open the **Record repayment** dialog:

- **Amount (₹)**: for example 500 or 500.50.
- **Received in**: the bank or cash account that received the money. If you have none, the dialog says "Add a bank or cash account first."
- **Date**: when you received the money.

Choose **Record repayment** in the dialog to save. It shows **Recording…** while it works.

## Importing statements

Statements let you bring transactions in from a bank. Each import is reviewed before anything is saved.

The **Statements** section lists every upload you have made, with its status:

- **Uploaded**, **Reading file**, **Ready to review**, **Committed**, or **Failed**.

Choose **Review** on a statement to open its review. Choose **Upload statement** to start a new import.

![Statement review](media/statement-review.webp)

### Upload

The **Upload statement** dialog asks for:

- **Account**: the account the statement belongs to, or **New account from this statement**. A CSV needs an existing account.
  With a bank PDF, FinSight uses the matching account, or adds it from the PDF with its opening balance.
- **Statement type**: **Statement file (CSV)** or **Bank statement (PDF)**. The dialog says: "PDF works for SBI, HDFC, ICICI and Axis account statements, also scanned ones."
- The file. Choose a `.csv` file for CSV, or a `.pdf` file for PDF. A wrong file type gets "Choose a file that ends in .csv." or "Choose a file that ends in .pdf."

Choose **Upload** to send the file. It shows **Uploading…** while it works. A scanned PDF can take up to five minutes. The dialog says
"Still reading. A scanned statement can take up to 5 minutes. Keep this page open."

For a CSV, the columns and formats are in the README, in the section [CSV statement format](../README.md#csv-statement-format).
Files are limited to 25 MB and 20,000 data rows.

### Locked PDFs

If the PDF is locked, the dialog asks for **PDF password**. Banks often explain the password in the email that brought the statement.
Tick **Remember this password for <account name>** to save it for that account only. The password is encrypted on the server.
Choose **Forget password** on the account to remove it. Closing the account also removes it.

Messages include "This PDF is locked. Enter its password, then upload again." and "That password does not open this PDF. Check it and try again."

### Scans

A scanned PDF is read by text recognition on this computer. It can misread dates, descriptions, or a faint row.
A scan is read for up to 10 pages. A scan is refused when a row does not match the running balance, when dates are out of order,
or when text could not be read.

The review of a scan shows a **Scan check** switch. The text says: "This statement was read from a scan. Text recognition can misread
dates and descriptions or miss a faint row, so compare it with the original before you approve anything." Turn the switch on only after
you have checked every row, the closing balance and the opening balance (if printed) against the original. **Download original** saves the file
so you can compare it.

### Review

The review page is titled **Statement review**. It has three parts.

- **Summary** shows **Account**, **File**, **Period**, **Rows**, and **Reconciliation**. Reconciliation reads "Not checked yet",
  or "Matches the closing balance", or "Not checked: the file states no closing balance".
- Transactions (count) lists every row. Each row shows its direction ("In" or "Out"), its amount, and a status:
  - **Needs review**: choose **Approve** or **Reject**.
  - **Auto-approved**: choose **Reject** to refuse it.
  - **Approved**: choose **Reject** to refuse it.
  - **Rejected**: choose **Approve** to accept it.
  - **Duplicate**: choose **Not a duplicate** if it is a new transaction.
  - **Committed**: no action.

  A row without a category can be given one from its **Category** list. Choose **Approve all pending** to approve every row
  still waiting. The button shows **Approving…** while it works.
- **Commit** saves the approved rows into your ledger. Choose **Commit statement** to save. It shows **Committing…** while it works.

Commit is blocked until the statement is ready. The commit panel explains why:

- "This statement has not been reconciled yet, so it cannot be committed."
- "The statement does not reconcile with its closing balance, so it cannot be committed yet."
- "<n> rows still need a decision." Approve or reject every pending row to commit.
- "Confirm above that the scan matches the original."
- "This statement belongs to a different account number. Discard it, then upload it to the right account."

A row that cannot be checked against the running balance is shown in a reconciliation warning with its page and row number.
Choose **Show the row in the PDF** on that row to see a picture of the printed row, so you can compare it with what FinSight
read. Choose **Hide the picture** to close it. The picture works for text PDFs only. A locked PDF needs its saved password, and
the picture is drawn on request and never stored. Only one picture is drawn at a time, and two more can wait.

Reconciliation compares the rows with the closing balance printed on the statement. A file that states no closing balance, such as a CSV without a balance column, cannot be checked: the page says so, and shows **Not in the file** for the missing balances. You can still commit it, but compare the rows with your bank first. A statement that adds up is ready to commit once every row has a decision.

### Built-in shops

FinSight knows about 40 well-known shops, such as Swiggy and Uber. They get a category when you create one with the matching
name: Food, Groceries, Shopping, Transport, Travel, Subscriptions, Utilities, Entertainment, Health or Fuel. A shop that already
has a category keeps it. Categories created before 1.1.0 are not linked this way: for those, correct the category of a shop
once and FinSight remembers it.

### Similar shop names

If you turn this on, FinSight can suggest the category of a shop with a similar name for a row that no rule matched. It
never suggests a merchant. The row stays **Needs review** with the category already chosen: check it, then approve or
change it. A row that is approved automatically as a transfer or card EMI gets no suggestion.

This is off until someone on this computer adds two model files and sets the folder. The steps are in
[docs/DOCKER.md](DOCKER.md#similar-shop-names). Without them, there are no suggestions and imports work as before.

### Discard

**Discard statement** removes an upload you have not committed. It opens the **Discard this statement?** dialog.
Choose **Discard statement** to confirm, or cancel. A committed statement cannot be discarded: the page says "This statement was already committed, so it cannot be discarded."

Discarding lets you upload the same file to a different account.

### Duplicates

FinSight checks each row against transactions you already have. A matching row is marked **Duplicate**. You can accept it with
**Not a duplicate**. A file you have already uploaded is refused with "This file was already uploaded."

### Limits of imports

Only CSV files and text or scanned bank PDFs of SBI, HDFC, ICICI and Axis account statements are supported. See [Limits](#limits).

## Investments

Open **Accounts**, then **Investments**. The header reads **Investments**. Its actions are **Add holding** and, when you
have a mutual fund or demat account, **Import a statement**.

Holdings belong to an investment account: a demat account, a mutual fund account, a fixed deposit, or a PF, EPF or PPF
account. Add one on the Accounts tab first.

### Holdings

Each holding has a row with these figures:

- **Units** and **Price per unit**, for funds and shares. A fixed deposit or provident fund shows its value only.
- **Value**, and **Gain**, the difference from the cost you entered. Without a cost, the page says **Cost not added**.
- **Result** for a sold or matured holding: **Profit made**, or **Loss made** when it is negative.
- **Yearly return**, worked out from your purchases, sales and payouts.

The row menu has **Edit**, **Purchases and payouts** and **Delete**. Edit is unavailable on a closed account.

Holding fields in **Add holding** and **Edit holding**:

- **Name**, **Class** (Equity fund, Debt fund, Hybrid fund, Share, ETF, Gold bond, Fixed deposit, EPF or PPF), and
  **Account**.
- **ISIN (optional)**. An ISIN is 12 letters and digits, such as `INF200K01UT4`. It can be changed but not removed.
- **Folio number (optional)**.
- **Units** and **Price per unit (₹)**, or **Current value (₹)** for a fixed deposit or provident fund.
- **Cost (₹)**: what you paid in total. Leave it blank if you do not know it.
- **Value date**.

### Purchases and payouts

**Purchases and payouts** lists the entries of one holding. **Add entry** takes a **Kind**, **Date**, **Amount (₹)**
and, except for a payout, **Units**. The kinds are **Bought**, **Sold**, **Payout received** and **Dividend reinvested**.
Each entry can be deleted.

### Yearly return and why it may be missing

The yearly return (XIRR) counts when you put money in and took it out. FinSight shows it only when your entries explain
the holding. Where it is not shown, the page says why:

- "Add your purchases to see the yearly return." Nothing has been entered yet.
- "Your entries do not match this holding's units or value date." Units or dates do not add up. For a fixed deposit or
  provident fund the text names the cost or value date instead.
- "Shown after 90 days of history." The first entry is less than 90 days old.
- "Cannot be worked out from these entries."

The total shows **Yearly return** once the holdings can be worked out, with a note of how much of the value it covers.

### Total and allocation

The total value is the sum of the holdings. **Gain** is shown only where a cost is added, and the page names how much of
the value that covers. **Allocation** shows each asset class with its share of the total.

### Sold or matured

Holdings that have been sold or matured are listed under **Sold or matured (N)**, folded away by default.

### Holdings and net worth

Holdings do not change net worth by themselves. Net worth uses the account's ledger balance. When an account's holdings
add up to a different figure, a note on the account says so, with a **Use the holdings value** button.

Choosing it opens **Use the holdings value**. It says that FinSight records a value update dated today, so net worth uses
that figure, and that it does not count as income or spending. Confirming posts the update. If the holdings changed
meanwhile, the dialog asks you to check the figures again.

Prices are typed in or come from a statement you import. FinSight does not download live prices.

### Import a statement

Import a detailed CAS (consolidated account statement) of CAMS or KFintech from the **Investments** page.

1. Choose **Import a statement** and pick the **Account**. Only mutual fund and demat accounts are listed.
2. Choose the PDF file. It must end in `.pdf`. Add the **Password (optional)** if the file has one; the hint is often
   your PAN in capital letters.
3. Choose **Check statement**. FinSight reads the file and shows each scheme with its units, value, value date, new
   entries and status: **New**, **Will be updated**, **No change**, or **Older than what you have**. Nothing is saved yet.
4. Choose **Import N holdings** to save it.

The file and the password are not kept. Importing the same statement again adds nothing twice, and an entry you typed by
hand with the same date, kind, amount and units is not added again.

A line that FinSight cannot place with certainty refuses the whole file, and nothing is saved. The page shows a reason.
Summary CAS files, NSDL and CDSL statements, scans and figures that do not add up are refused too. See [Limits](#limits).

## Plan

![Plan page](media/plan.webp)

![Bill calendar](media/bill-calendar.webp)

Plan holds your budgets, bills, goals, the tax summary and your categories. The page header reads **Plan**.

### Budget

**Budget** shows the month's limit and how much you have used. Use the previous and next month buttons to move between months.

- **Set budget** creates a budget for the month. The **Set budget** dialog asks for **Total limit (₹)** for the whole month.
  Each category can have its own limit, labelled "<category> limit (₹)", with an **Alert at** level. The default alert is 80%.
  Choose **Save budget** to save.
- Once a budget exists, More actions for the month's budget offers **Edit budget** and **Remove budget**.
- **Remove budget** asks for confirmation. **Keep budget** cancels. **Yes, remove budget** removes it.

The progress bar is labelled **Budget used**, and each category shows "<category> used".

Budgets count entries by date. A reversed expense leaves the budget of its own month. A refund counts in the month you
received it. Categories are added on this page too.

### Bills

**Bills** lists recurring payments. Choose **Add bill** to open the **Add bill** dialog. Fill in:

- **Merchant**: the name the payment appears under on statements.
- **Amount (₹)**.
- **Category**: "Choose a category". Bills use expense categories.
- **Frequency**: Weekly, Monthly, Quarterly or Yearly.
- **Next due date**.
- **Mandatory**: tick it for a bill you must pay. Only mandatory bills reduce safe to spend.

Choose **Add bill**, or **Save bill** when editing. The merchant cannot be changed later. To rename a bill, delete it and add it again.

Each bill row has:

- **Mark paid**. This moves the due date forward by one period. It does not record a payment.
- **More actions for <merchant>**, with **Edit**, **Pause** or **Resume**, and **Delete**. A paused bill is labelled **Paused**. **Delete** asks for **Confirm delete**, or **Cancel**.

Payments are matched to bills automatically. A payment to the same merchant for a similar amount, a few days before the due date, counts as paid.

Use **List** or **Calendar** at the top of the section. **Calendar** shows bills by due date for each month.
The agenda lists bills under **Overdue from earlier** first.

**Suggested** lists charges that repeat, found from your transactions. Choose **Add** to turn one into a bill, or **Dismiss**
to hide it. Nothing is added until you choose **Add**.

**Price up** and Up and a percentage appear on a bill whose latest charge is higher than its expected amount. The badge
shows the rise, so you can check whether the price changed.

### Goals

**Goals** tracks savings targets. Choose **Add goal** to open the **Add goal** dialog. Fill in:

- **Name**.
- **Target amount (₹)**.
- **Amount set aside (₹)**: what you have saved so far.
- **Monthly contribution (₹)**.
- **Target date**.
- **Priority (1 to 99)**.
- **Status**: **Active**, **Paused** or **Completed**.

Choose **Save goal** to save. A goal row shows a bar labelled "<name> set aside", and **Done** when it is complete.
**More actions for <name>** offers **Edit** and **Delete**. Money set aside for active goals is kept out of safe to spend.

### Tax

**Tax** shows totals for each tax section for an Indian financial year, from April to March. Choose the year in **Financial year**.
Expenses show up here when you set their **Tax section**. Income is not included, even with a tax section.

The totals are shown against the old-regime limits as information only: 80C ₹1,50,000, 80D ₹25,000, 80CCD ₹50,000 and 24B ₹2,00,000.
Each limit has a bar labelled "<section> used".

Choose **Download CSV** to save the selected year as a CSV file. The button reads **Preparing…** while it works.
With no tagged transactions, the section says: "No tax-tagged transactions in this year. Set a tax section on a transaction to see it here."

### Categories

**Categories** lists your spending and income categories, grouped under **Spending** and **Income**.
Choose **Add category** to open the **Add category** dialog. Fill in:

- **Name**.
- **Type**: **Spending** or **Income**.
- **Tax section**, if the category is tax related.
- **Essential spending**: tick for needs, so the category counts as essential on Home.
- **Hide from the assistant**: keeps the category private from AI. See [below](#hiding-a-category-from-the-assistant).

Choose **Add category** to save. Each category you added has **More actions for <name>**, with **Hide from the assistant** or
**Show to the assistant**. Spending categories also have **Mark as essential** or **Mark as optional**.
If a change fails, the page shows "Could not change this category. Try again."

#### Hiding a category from the assistant

A hidden category has a **Private** tag. The assistant, the monthly summary and any AI tool connected through the MCP
server then see only one combined amount called "Private" for all hidden categories. They do not see the names, or the
transactions, bills and budget lines in them. Shops you use only for hidden categories are left out too.

- Totals, safe to spend and tax section totals still include the amounts.
- If you ask about a hidden category, the assistant says that it cannot see it.
- Your own pages, such as Home and Transactions, still show everything.
- A shop's name and its bills can still appear if you also use it for other categories.
- Repayments of shared expenses are hidden when FinSight cannot tell that they belong to a category you show.
- Earlier answers in an open chat are sent along with your next question. Those that name a hidden category or shop are
  left out, but choose **Clear conversation** after hiding a category to be sure.

## Assistant

![Assistant page](media/assistant.webp)

The Assistant answers questions about your money and writes a monthly summary. It runs on a model on this computer through
Ollama. Chat and the monthly summary are never sent to a cloud service. The optional cloud review is off until you turn it on (see [Cloud review](#cloud-review-optional)). The header reads **Assistant**, and beside it is the privacy line:
"Private: runs on this device and only reads your numbers."

### Status

A status pill at the top shows whether the assistant is ready:

- **Checking the local AI…**: the app is checking.
- **Model not installed**: the model is missing. The card explains how to install it and offers **Copy command**.
  It shows **Copied** after you copy it. **Check again** rechecks the status.
- **Assistant offline**: Ollama is not running. The card says "The local AI is not running". Start Ollama, then choose **Check again**.

The chat is disabled until the assistant is ready. The composer says "Chat turns on when the local AI is ready."

### Asking a question

Type in the box labelled **Your question**, with the placeholder "Ask about your money". Press **Enter** to send, or **Shift+Enter** for a new line.
Choose the send button, labelled **Send**, to send it too. Four suggestions appear as chips to start with:

- "How much can I safely spend this week?"
- "Where did most of my money go this month?"
- "Which bills are due soon?"
- "Am I on track with my goals?"

While an answer is being written, Send is disabled. Only one question runs at a time.

Each answer lists what the assistant looked up. The labels are:

- **Monthly summary**, **Transactions**, **Spending by category**, **Spending by merchant**, **Accounts**, **Bills**,
  **Budgets**, **Goals**, **Tax**, **Merchants**.

An answer that used no data says "Answered without looking up your data". If a reply fails, the page says "The assistant could not answer. Try again." with **Try again**.
Choose **Clear conversation** to empty the chat. It is disabled while a request runs.

The assistant can only read your numbers. It cannot change your ledger. A small model can misread a figure, so check anything important
against the page it came from.

### Monthly summary

The **This month** card shows **Spent**, **Income** and **Net** for the month. Choose **Summarise my month** to ask the assistant for a written summary.
The button reads **Summarising…** while it works, and the page notes that it can take up to two minutes. If it fails, it says
"Could not summarise your month. Try again."

The summary uses figures FinSight has already worked out. It does not look anything up.

### Cloud review (optional)

The cloud review asks Google Gemini or OpenAI to comment on your monthly totals. It appears as a **Cloud review** card
on the Assistant page, and only if the server owner has set it up with a key. To ask for a review:

1. Choose **Review what would be sent**.
2. Read the dialog. It names the provider and host, and says what is left out. Choose **Show the exact request** to
   see the request as it would be sent.
3. Choose **Send to** the provider only if you agree. Choose **Cancel** to send nothing.

Approval works once, for ten minutes, for that request and that device. If the figures change, FinSight says so and
asks you to review again. If a send fails, the approval is used up, so review again to get a new one. The figures are
rounded to the nearest Rs 500, and account names, merchants, payment dates and descriptions are not included.

### Limits

- The assistant needs Ollama and the model on this computer. Without them it is offline.
- Answers can be wrong. Check them.
- Each question and summary has a time limit. Answers that take longer stop with an error.

## Privacy and devices

![Privacy and devices page](media/privacy.webp)

Choose **Privacy** at the bottom of the navigation to open **Privacy and devices**.

### Devices

**Signed-in devices** lists every browser signed in to FinSight. Each row shows the device name and when it was last used.
Choose **Sign out** on a row to sign that device out. The dialog asks **Sign out this device?**. Choose **Sign out device** to confirm,
or **Cancel**. Use **Sign out** in the header to leave this browser.

### Your data

The **Your data** panel states where your data lives:

- "Your ledger and statement files are stored on the computer that runs FinSight."
- "Uploaded statement files are encrypted."
- "The assistant uses an AI model on that computer."

### Backups

The **Backups** section shows the status of encrypted backups. Backups are made every night and keep the newest copies.
The section shows when the last backup was saved, its size, and how many backups are kept. Choose **Back up now** to start one.
The button reads **Backing up…** while it runs.

Backups are off until a backup folder and a key are set on the server. The section then says:
"To turn them on, choose a backup folder and create a key on the computer that runs FinSight. The README explains how."

The section may warn you about:

- "The last try failed on <date>." followed by the reason.
- "The newest backup is more than two days old."
- "The second copy failed. Check that its disk or folder is connected."
- A count of statement files missing from the backup.

When backups are locked, the section says: "Backups are locked. Only your key file opens them, so keep it away from this computer." The full steps for backups and restoring are in
[docs/BACKUPS.md](../docs/BACKUPS.md).

## Keyboard use and accessibility

- Press **Tab** to move through controls. A **Skip to content** link at the top of each page moves straight to the page.
- The day strip on Home moves with the arrow keys, **Home** and **End**.
- Charts have a table or a text summary for screen readers.
- Statuses use text as well as colour. For example, a warning is marked with "Heads up" and an overdue bill is labelled "Overdue".

The app has a dark theme only. There is no light theme and no setting to change it.

## Limits

These parts of FinSight are not built yet:

- Credit card PDFs are not supported. Uploads of these are rejected.
- Offline use and offline sync are not built. You need a connection to the server.
- The cloud review has never been tried with a real key or provider. It covers the monthly review only; chat does not use it.
- Phone access through Tailscale is written up in [docs/DOCKER.md](DOCKER.md#phone-and-other-devices), but it has not been tried with FinSight or on a real phone.

Investments:

- Prices are typed in or come from an imported statement. FinSight does not download live prices.
- A CAS is read only when it is a detailed statement of CAMS or KFintech with selectable text. Summary CAS files, NSDL
  and CDSL statements, scans, and statements whose figures do not add up are refused, and so is any statement with a
  line that FinSight cannot place with certainty. The whole file is refused in that case.
- The CAS reader was written from an assumed layout and has only been tried with made-up statements. It has not
  met a real CAS.
- The reader assumes that the amount of a sale or a dividend payout is printed before the STT or TDS deducted from it.
  This is not confirmed against a real file.

Other limits:

- Refunds are recorded from the purchase, not from the add dialog. Money back in a statement is imported as income
  unless it matches a refund you recorded first.
- Bank PDF support covers SBI, HDFC, ICICI and Axis account statements. Other layouts are refused.
- Similar shop names need the model files on this computer. Without them there are no suggestions. The row picture and the
  similar-name suggestions have not been tried with real bank statements.
- Scanned PDFs are read on this computer and need a careful check before commit.
- Amounts, dates and accounts cannot be edited. Reverse the transaction and add a new one. A reversed transaction cannot be changed.
- Statements of one account must be committed oldest first, and none may start before the account's opening date.
- Amounts are stored as whole paise.
- Nothing is deleted from the ledger.
