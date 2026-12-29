# FinSight tutorial

This tutorial takes you from nothing to a useful month of data. It takes about 30 minutes. You will start
FinSight, add your accounts and transactions, import a bank statement, set a budget, and turn on backups.

FinSight runs on your own PC. Nothing is sent to a server on the internet unless you turn on the optional cloud review and approve a request. Use a browser on this PC at
`http://localhost:8080`.

Before you start, follow the first start in [DOCKER.md](DOCKER.md#first-start). You need Docker Desktop, a
`.env` file with the three secrets filled in, and a password of at least 12 characters.

## Lesson 1: Start FinSight and create your sign-in

You will learn how to start the app, create the owner account, and sign in.

1. Start the app from the FinSight project folder:

   ```powershell
   docker compose up -d --build
   ```

2. Open http://localhost:8080 in your browser. The Setup screen appears, because no owner exists yet.

3. Fill in the Setup screen:
   - **Password**: at least 12 characters. Use a password you can remember.
   - **Confirm password**: the same password again.
   - **Device name**: a name for this browser, for example `Home laptop`. It appears in your device list.
   - **Setup code**: the value you put in `FINSIGHT_SETUP_TOKEN` in `.env`.

4. Choose **Finish setup**. The app signs you in.

5. Open `.env` and remove the `FINSIGHT_SETUP_TOKEN` line, or leave it empty. Then apply the change:

   ```powershell
   docker compose up -d
   ```

![The Setup screen](media/setup.webp)

Check: the Home tab opens. The navigation shows **Home**, **Transactions**, **Accounts**, **Plan** and
**Assistant**. Closing the browser does not sign you out. To do that, choose **Sign out**. The Sign in screen
then appears, and your password takes you back in.

## Lesson 2: Add your accounts

You will learn how to add a bank account and a credit card, and what the account type and opening balance
mean.

1. Open the **Accounts** tab.
2. Choose **Add account**.
3. Fill in the fields:
   - **Account name**: a name you will recognise, for example `HDFC savings`.
   - **Account type**: choose the type that matches the account. Bank and cash types include **Savings account**
     and **Current account**. Cards include **Credit card**.
   - **Institution**: the bank's name.
   - **Opening date** and the opening balance: the balance on that date. Use your balance from a statement or
     your bank app.
4. Save the account. Repeat for each account you use.

Think about the opening date first. FinSight refuses a statement that starts before it. To import past months, use
the balance at the start of the oldest statement you want, with that date.

You can correct the name, type, opening balance and opening date later with **Edit account**. Once you have imported a
bank statement into an account, the statement sets its opening balance and you can no longer change it.

Check: each account appears on the **Accounts** tab with its current figure. The net worth figure at the top
shows the total of your accounts.

## Lesson 3: Add categories and your first transactions

You will learn how to add a spending category and record an expense.

1. Open the **Plan** tab. In the **Categories** section, choose **Add category**. Name it, for example `Groceries`,
   and choose the expense type.
2. Open the **Transactions** tab and choose **Add expense**. The **New transaction** dialog opens.
3. Fill in the fields:
   - **Amount (₹)**: for example `450.00`.
   - **Date**: the day you paid.
   - **Account**: the account the money left.
   - **Category**: for example `Groceries`.
   - **Description (optional)**: for example `Vegetables`.
4. Choose **Add expense**.
5. Add two or three more transactions. Use **Income** for money you received, and **Transfer** for money you
   moved between your own accounts.

Check: the transactions appear on the **Transactions** tab, newest first. The account figure on the **Accounts**
tab changes by the same amount.

![Adding a transaction](media/add-transaction.webp)

## Lesson 4: Split a bill with friends and settle it

You will learn how to record a shared expense and record when a friend pays you back.

1. On the **Transactions** tab, choose **Add expense**.
2. Enter the full amount you paid, for example `1200.00`, and choose a category.
3. In the **Split with friends** section, choose **Add person** for each friend. Enter the amount each person
   owes you. The rest is your share.
4. Choose **Add expense**.
5. Open the **Accounts** tab and find the **Owed to you** section. Each person you split with appears there.
6. Choose **Record repayment** when a friend pays you back. Fill in **Amount (₹)** and **Received in**, the
   account the money arrived in. Then choose **Record repayment** again to save it.

Check: the person's line shows the amount repaid. Once they have paid in full, the split is settled. Someone who
has paid you back cannot be removed from the split.

## Lesson 5: Import a statement

You will learn how to import a CSV statement, review its rows, and commit it. The example below is made up. Its
balances add up, so it reconciles.

Save this text as a file named `sample-statement.csv`:

```text
Date,Description,Debit,Credit,Balance
02/12/2026,Grocery store,1200.00,,8800.00
03/12/2026,Salary credit,,50000.00,58800.00
05/12/2026,Electricity bill,2300.50,,56499.50
10/12/2026,Restaurant,850.00,,55649.50
12/12/2026,Refund from shop,,450.00,56099.50
15/12/2026,Mobile recharge,299.00,,55800.50
```

Each row has one amount, either in **Debit** (money out) or **Credit** (money in). The **Balance** column is the
running balance after the row. The first row's balance, minus its credit, plus its debit, gives the opening
balance. Here that is `10000.00`. The last balance is `55800.50`. The file is read as UTF-8, and the dates are
day first. See [the CSV format in the README](../README.md#csv-statement-format) for every accepted name.

1. Make an account for this statement, if you do not have one yet. Use an opening balance of `10000.00` on a date
   no later than `02/12/2026`. The app does not compare it with the statement for you, so if they differ
   the account will show a different balance from your bank.
2. Open the **Accounts** tab, then the **Statements** section, and choose **Upload statement**.
3. Choose the **Account** you made in step 1. The **CSV file** option is available only for an existing account.
4. Choose the file under **Statement file (CSV)**, then choose **Upload**.
5. The **Statement review** screen opens. Check the **Summary**:
   - **Opening balance** is `10,000.00` and **Closing balance** is `55,800.50`.
   - **Reconciliation** shows **Matches the closing balance**. If it shows **Differs by** an amount, the file is
     wrong: a row is missing or repeated, or a figure is mistyped. Discard the statement, fix the file and upload it
     again.
6. Look at each row. A row with **Needs review** waits for you. Choose **Approve** to accept it or **Reject** to
   leave it out. **Approve all pending** accepts every row that is waiting.
7. Set a category for each row that needs one, using the **Choose a category** list.
8. In the **Commit** section, choose **Commit statement**. The rows are saved to the account. A committed statement
   cannot be changed. To remove a statement that is not committed, choose **Discard statement**.

![Reviewing a statement](media/statement-review.webp)

Check: the **Commit** section shows the statement as committed, and the account figure on the **Accounts** tab is
`55,800.50`. If the commit is refused, see
[Commit is refused](TROUBLESHOOTING.md#commit-is-refused).

## Lesson 6: Set a budget, a bill and a goal

You will learn how to plan your month on the **Plan** tab.

1. Open the **Plan** tab.
2. In the **Budget** section, choose **Set budget**. Enter a **Total limit (₹)** for the month. You can also set a
   limit for each category. Each category has an **Alert at** level from 50% to 100%. The default is 80%.
3. In the **Bills** section, choose **Add bill**. Enter the bill's name, its amount, its **Frequency**, and its
   **Next due date**. FinSight reminds you of a bill that is due in the next 7 days.
4. In the **Goals** section, choose **Add goal**. Enter the **Target amount (₹)**, the **Target date**, the
   **Monthly contribution (₹)**, and a **Priority (1 to 99)**. A lower number is a higher priority.

Check: the **Budget** section shows how much of the limit you have used this month. The bill appears under
**Bills**, and the goal appears under **Goals** with its progress.

## Lesson 7: Read Home

You will learn what each part of the **Home** tab shows.

1. Open the **Home** tab.
2. **This month** shows what you have spent, what you received and your net worth.
3. **Where it went** shows your spending by category.
4. **Coming up** lists your bills that are due soon, and any that are overdue.
5. **Six months** shows how your spending has changed over the last six months.
6. **Highlights** lists notable changes, such as a category that rose sharply. These come from your own figures.
   No AI is used for them.

![The Home tab](media/home.webp)

Check: the figures on **Home** match the transactions you added. If a figure looks wrong, open the transaction on
the **Transactions** tab and check its amount, date and category.

## Lesson 8: Ask the assistant (optional)

You will learn how to ask questions about your money with the local AI assistant. This lesson is optional. The
app works without it.

1. Install Ollama and the model, as described in the README under
   [The AI assistant](../README.md#the-ai-assistant). With Docker, also follow
   [The AI assistant](DOCKER.md#the-ai-assistant).
2. Open the **Assistant** tab. The status line shows **Checking the local AI…**, then **On this device** and the
   model name when it is ready.
3. Type a question in the box that says **Ask about your money**, for example `What did I spend on groceries this
   month?`, and choose **Send**.
4. The answer lists the lookups it made. Check any figure that matters against the **Transactions** tab. A small
   model can misread a figure.
5. Choose **Clear conversation** to start again.

![The Assistant tab](media/assistant.webp)

Check: the answer matches the figure on the **Home** tab. If the assistant is not ready, the page says what to do.
See [The assistant is not ready, slow or busy](TROUBLESHOOTING.md#the-assistant-is-not-ready-slow-or-busy).

## Lesson 9: Turn on backups

You will learn that backups are encrypted, nightly, and that the private key must be kept off this PC.

1. Follow [Set up backups](BACKUPS.md#set-up-backups). Use the section for Docker or the one for running without
   Docker.
2. Move the private key file off this PC, as the guide says. Without it, no backup can be opened.
3. Run a backup now, and check the result, as the guide describes in
   [Check that a backup works](BACKUPS.md#check-that-a-backup-works).
4. Open the **Privacy** page from the navigation. The backup status appears there. Choose **Back up now** to
   make a backup at any time.

![The Privacy page](media/privacy.webp)

Check: the **Privacy** page shows the time and size of your newest backup, and does not show **Backups are off.**.
If it shows a message, find it in the
[Privacy page messages](BACKUPS.md#privacy-page-messages) table.

## Where next

- Add the rest of your accounts and import their statements each month.
- Read [DOCKER.md](DOCKER.md) for daily use, updates and the list of settings.
- Read [BACKUPS.md](BACKUPS.md) before you need a restore, and practise one restore.
- Keep [TROUBLESHOOTING.md](TROUBLESHOOTING.md) open for the first problem you meet.
