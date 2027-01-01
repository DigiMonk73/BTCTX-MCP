#!/usr/bin/env python3
"""
Writes backend/assets/csv_import_instructions.pdf, the CSV import guide the
app serves (GET /api/import/instructions). Run it after changing the guide:

    python backend/scripts/generate_csv_instructions_pdf.py
"""

from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

COLUMNS = [
    ["Column", "Required", "Description"],
    ["date", "Yes", "Date/time (ISO8601 preferred). Without a timezone it is in your tax timezone (Settings → Account); a date alone means noon"],
    ["type", "Yes", "Transaction type: Deposit, Withdrawal, Transfer, Buy, Sell"],
    ["amount", "Yes", "BTC (up to 8 decimals, a point for decimals, no comma or thousands separator), or USD for a dollar account's rows (a bank, an exchange's USD). BTC Transfer: what left the account, fee included. USD Transfer (between dollar accounts): what arrived, fee on top. Withdrawal: what the recipient got, fee on top"],
    ["from_account", "Yes", "Source account: one of your accounts by its name in Settings, or External"],
    ["to_account", "Yes", "Destination account: one of your accounts by its name in Settings, or External"],
    ["cost_basis_usd", "Conditional", "Buy: USD paid for the BTC, before the fee (the fee column is added to the basis). BTC Deposit: required (0 if unknown); Income/Interest/Reward/Rebate blank = that hour's value; Inherited: its value on the date of death (the estate's own value, if it has one), blank = the price at noon that day in the tax timezone"],
    ["proceeds_usd", "Conditional", "Sell: gross USD, before the fee (the fee is subtracted). Spent withdrawal: value received, before the network fee (the fee's value is subtracted); blank = that hour's value"],
    ["fee_amount", "No", "Fee amount (never also included in cost_basis_usd or proceeds_usd); in BTC: up to 8 decimals, a point for decimals, no comma or thousands separator"],
    ["fee_currency", "No", "USD or BTC. Blank = USD for a Buy or Sell, else the currency of the account it's paid from (a deposit's: the account it goes into), the only one it may be in"],
    ["source", "No", "For Deposits: N/A, MyBTC, Gift, Inherited, Income, Interest, Reward, Rebate"],
    ["purpose", "Conditional", "A BTC withdrawal (from a wallet or an exchange's BTC): Spent, Gift, Donation or Lost. From a bank or an exchange's USD: any short text on one line, or blank; Spent, Gift, Donation or Lost isn't kept there"],
    ["notes", "No", "Optional notes for your own copy of the file (one line): BitcoinTX doesn't store notes, so they aren't kept when the file imports, and the preview warns if any row has text here"],
    ["fee_usd", "No", "Transfer/Withdrawal with a BTC fee: what the fee was worth in USD. Blank = fee x that hour's BTC price"],
    ["fmv_usd", "No", "Gift, Donation or Lost withdrawal: its fair market value when it left (shown in the tax report); blank = the BTC price when its hour began x the amount (that day's where there's no hourly price), or blank without a price"],
    ["broker_reporting", "No", "Sell/Withdrawal: only when your broker's 1099-DA/1099-B differs: none, proceeds or basis. Blank = automatic"],
    ["fee_usd_typed", "No", "With fee_usd: yes (or blank) if you typed that value, no if it came from the price (the export writes it)"],
    ["cost_basis_typed", "No", "Income/Interest/Reward/Rebate/Inherited deposit with cost_basis_usd: yes (or blank) if you typed it, no if it came from the price (the export writes it)"],
    ["acquired_at", "Conditional", "MyBTC or Gift deposit into a wallet or an exchange's BTC: when the coins were first acquired (by the giver, for a gift); blank = the deposit's date. Inherited: the date of death (required)"],
    ["proceeds_typed", "No", "Spent withdrawal with proceeds_usd: yes (or blank) if you typed them, no if they came from the price (the export writes it)"],
    ["price_moment", "No", "With a value from the price: hour (the BTC price when its hour began, UTC) or day (that day's 00:00 UTC price). Blank = day (the export writes it)"],
    ["fmv_typed", "No", "Gift/Donation/Lost withdrawal with fmv_usd: yes (or blank) if you typed it, no if it came from the price (the export writes it)"],
]

TYPES = [
    ["Type", "Description"],
    ["Deposit", "Money or BTC coming in from outside (BTC you held elsewhere, a gift received, income; dollars into a bank or an exchange's USD)"],
    ["Withdrawal", "Money or BTC leaving (BTC spent, given, donated or lost; dollars out of a bank or an exchange's USD)"],
    ["Transfer", "Moving money or BTC between your own accounts (not a sale; a BTC network fee is a small disposal). A wallet to itself: a consolidation, where only the fee is recorded"],
    ["Buy", "Purchasing BTC on an exchange with USD"],
    ["Sell", "Selling BTC on an exchange for USD"],
]

ACCOUNTS = [
    ["Account", "Description"],
    ["Your accounts", "Your banks, wallets and exchanges, each by its name in Settings (in any case). A bank holds "
                      "USD, a wallet BTC; an exchange has two accounts, \"<name> USD\" and \"<name> BTC\". A hidden "
                      "account still imports, with a warning"],
    ["Bank", "Your first bank account (USD)"],
    ["Wallet", "Your first self-custody Bitcoin wallet"],
    ["Exchange USD", "Your first exchange's USD balance"],
    ["Exchange BTC", "Your first exchange's BTC balance"],
    ["External", "Outside your portfolio (source for deposits, destination for withdrawals)"],
]

SOURCES = [
    ["Value", "Description"],
    ["N/A", "Not applicable or unspecified"],
    ["MyBTC", "BTC you already owned (transferring in)"],
    ["Gift", "Received as a gift (cost_basis_usd: the giver's basis, 0 if unknown)"],
    ["Inherited", "Inherited from someone who died: acquired_at is the date of death (required), cost_basis_usd its value that day (or on the estate's alternate valuation date; a Form 8971 value that increased the estate tax caps it); always long-term, INHERITED on Form 8949"],
    ["Income", "Payment for goods/services"],
    ["Interest", "Earned as interest"],
    ["Reward", "Mining, staking, or a sign-up or referral bonus (income)"],
    ["Rebate", "Bitcoin back for spending, such as a rewards card's sats-back (not income; its value is its cost basis)"],
]

PURPOSES = [
    ["Value", "Description"],
    ["Spent", "Used to purchase goods/services (taxable sale)"],
    ["Gift", "Given as a gift"],
    ["Donation", "Donated to charity"],
    ["Lost", "Lost or stolen BTC"],
]

ACCOUNT_RULES = [
    ["Type", "From Account", "To Account", "Required Fields"],
    ["Deposit", "External", "Any of your\naccounts", "Into a bitcoin account (a wallet, or an exchange's BTC):\ncost_basis_usd required (0 if unknown);\nIncome/Interest/Reward/Rebate: blank = that hour's value;\nInherited: acquired_at (date of death) required;\nblank = the price at noon that day\nin the tax timezone"],
    ["Withdrawal", "Any of your\naccounts", "External", "From a bitcoin account (a wallet, or an exchange's BTC):\npurpose required;\nproceeds_usd for \"Spent\""],
    ["Transfer", "One of your\naccounts", "Another of your\naccounts, in the\nsame currency; or\nthe same bitcoin\naccount", "Fee in the sending account's currency;\nto the same account (a consolidation):\na BTC fee is required, and only it\nis recorded"],
    ["Buy", "A bank, or an\nexchange's USD", "An exchange's BTC\n(the same exchange's,\nwhen paid from its USD)", "cost_basis_usd required;\nfee must be USD"],
    ["Sell", "An exchange's BTC", "The same\nexchange's USD", "proceeds_usd required;\nfee must be USD"],
]

DATE_FORMATS = [
    ["Format", "Example"],
    ["ISO8601 with Z (preferred)", "2024-01-15T10:30:00Z"],
    ["ISO8601 with timezone", "2024-01-15T10:30:00+00:00"],
    ["ISO8601 without timezone", "2024-01-15T10:30:00"],
    ["Date with time", "2024-01-15 10:30:00"],
    ["Date only", "2024-01-15"],
    ["US format with time (month first)", "01/15/2024 10:30:00"],
    ["US format date only (month first)", "01/15/2024"],
]

EXAMPLES = [
    ("Buy from Exchange USD:", "2024-01-15T10:30:00Z,Buy,0.012,Exchange USD,Exchange BTC,500.00,,5.00,USD,,,"),
    ("Buy paid from a bank:", "2024-01-20T08:00:00Z,Buy,0.05,Bank,Exchange BTC,2500.00,,10.00,USD,,,"),
    ("Sell (selling BTC on exchange):", "2024-02-15T11:30:00Z,Sell,0.3,Exchange BTC,Exchange USD,,15000.00,10.00,USD,,,"),
    ("Deposit (BTC entering your wallet):", "2024-01-20T14:00:00Z,Deposit,0.5,External,Wallet,21000.00,,,,Income,,"),
    ("Withdrawal (spending BTC):", "2024-03-01T09:00:00Z,Withdrawal,0.1,Wallet,External,,5500.00,,,,Spent,"),
    ("Transfer (moving between your accounts):", "2024-02-01T16:45:00Z,Transfer,1.0,Exchange BTC,Wallet,,,0.0001,BTC,,,"),
    ("Transfer of USD with a fee ($1,000 left the bank, $990 arrived: amount 990, the $10 fee on top):",
     "2024-02-03T12:00:00Z,Transfer,990.00,Bank,Exchange USD,,,10.00,USD,,,"),
    ("Transfer within the wallet (a consolidation: only the fee):",
     "2024-02-05T09:00:00Z,Transfer,0.4,Wallet,Wallet,,,0.00005,BTC,,,"),
]

COMMON_ERRORS = [
    ["Error", "Solution"],
    ["\"Database has X existing transactions\"", "Delete all transactions from Settings before importing"],
    ["\"Invalid type '...'\"", "Use exactly: Deposit, Withdrawal, Transfer, Buy, or Sell"],
    ["\"Invalid account '...'\"", "Use one of your accounts by its name in Settings, or External (the error lists them). Bank, Wallet, Exchange USD and Exchange BTC always mean your first bank, wallet and exchange"],
    ["\"... is hidden in Settings\" (a warning)", "The row imports; show the account again in Settings if you still use it"],
    ["\"cost_basis_usd is required for Buy transactions\"", "Add the USD paid for the BTC, before the fee"],
    ["\"proceeds_usd is required for Sell transactions\"", "Add the gross USD, before the fee"],
    ["\"A BTC withdrawal needs a purpose\"", "From a wallet or an exchange's BTC, add purpose: Spent, Gift, Donation, or Lost"],
    ["\"A Buy is paid from a bank or from an exchange's USD account\"", "Buy must be: from a bank or an exchange's USD, to an exchange's BTC (the same exchange's, when paid from its USD)"],
    ["\"A Sell is from an exchange's BTC account\"", "Sell must be: from an exchange's BTC, to the same exchange's USD"],
    ["\"A Deposit comes from External\"", "Deposit must be: from External, to one of your accounts"],
    ["\"A Transfer goes to another account: only a bitcoin account can send to itself\"", "Only a wallet or an exchange's BTC can send to itself (a consolidation); a dollar account can't"],
    ["\"A consolidation within the same wallet or exchange records only its network fee\"", "A transfer from a wallet (or an exchange's BTC) to itself needs its fee_amount in BTC"],
    ["\"The header has the column ... more than once\"", "A column BitcoinTX reads may be in the header only once: remove or rename the others (a column BitcoinTX doesn't read, such as one you added for yourself, may repeat)"],
    ["\"Date '...' is when the clocks change in ..., so its time is unclear\"", "A time without a timezone that your tax timezone's clocks skip or repeat (the hour daylight saving time starts or ends): write it with its offset, as the error shows, or in UTC (ending in Z)"],
    ["\"... a date with slashes that reads two ways\" (a warning)", "The rows import, read month first (05/03/2024 is May 3, 2024). If your file writes the day first, write its dates year first (2024-03-05)"],
    ["\"This file has text in the notes column: BitcoinTX doesn't store notes...\" (a warning)", "The rows import, and the notes are dropped: BitcoinTX doesn't store notes, so keep them in your own copy of the CSV if you need them"],
    ["\"A bitcoin amount takes no comma\", or \"A comma is read only as a thousands separator in dollars\"", "A point for decimals, in bitcoin and in dollars. A bitcoin amount or fee takes no thousands separator (2.5 or 1234, not 2,5 or 1,234); dollars may, in a cell with quotes (\"1,000.50\")"],
    ["\"a cell opens a quote (\") that is never closed\"", "A quote mark (\") starts a cell and nothing ends it: close it, or remove it"],
    ["\"a cell has more text after its closing quote (\")\"", "After the quote that ends a cell comes a comma or the end of the line, never more text, not even a space: remove what follows it, or the stray quote"],
    ["\"row N's cell in column X runs over more than one line\"", "Put that cell on one line: no cell may hold a line break. If it starts with a quote (\"), remove it: a stray quote joins the rows after it into one cell"],
]

TABLE_STYLE = TableStyle([
    ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor("#4a4a4a")),
    ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
    ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
    ('FONTSIZE', (0, 0), (-1, 0), 10),
    ('BOTTOMPADDING', (0, 0), (-1, 0), 8),
    ('TOPPADDING', (0, 0), (-1, 0), 8),
    ('BACKGROUND', (0, 1), (-1, -1), colors.HexColor("#f9f9f9")),
    ('FONTSIZE', (0, 1), (-1, -1), 9),
    ('TOPPADDING', (0, 1), (-1, -1), 6),
    ('BOTTOMPADDING', (0, 1), (-1, -1), 6),
    ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor("#cccccc")),
    ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
    ('VALIGN', (0, 0), (-1, -1), 'TOP'),
])


def generate_csv_instructions_pdf() -> Path:
    """Write the guide next to the app's other assets; returns its path."""
    output_path = Path(__file__).parent.parent / "assets" / "csv_import_instructions.pdf"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    guide = _Guide()
    story = [
        *guide.overview(),
        *guide.quick_start(),
        PageBreak(),
        *guide.field_reference(),
        PageBreak(),
        *guide.account_rules(),
        *guide.date_formats(),
        PageBreak(),
        *guide.examples(),
        *guide.troubleshooting(),
    ]
    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=letter,
        leftMargin=0.75 * inch,
        rightMargin=0.75 * inch,
        topMargin=0.75 * inch,
        bottomMargin=0.75 * inch,
    )
    doc.build(story)
    print(f"PDF generated: {output_path}")
    return output_path


class _Guide:
    """The guide's paragraph styles, and its sections as lists of flowables."""

    def __init__(self):
        sample = getSampleStyleSheet()
        self.title = ParagraphStyle(name="Title", parent=sample["Title"], fontSize=24, spaceAfter=20)
        self.heading1 = ParagraphStyle(
            name="Heading1Custom", parent=sample["Heading1"], fontSize=16, spaceBefore=20, spaceAfter=10,
            textColor=colors.HexColor("#333333"),
        )
        self.heading2 = ParagraphStyle(
            name="Heading2Custom", parent=sample["Heading2"], fontSize=13, spaceBefore=15, spaceAfter=8,
            textColor=colors.HexColor("#444444"),
        )
        self.normal = ParagraphStyle(name="NormalCustom", parent=sample["Normal"], fontSize=10, leading=14, spaceAfter=8)
        self.bullet = ParagraphStyle(name="Bullet", parent=self.normal, leftIndent=20, bulletIndent=10, spaceAfter=4)
        self.code = ParagraphStyle(
            name="Code", parent=self.normal, fontName="Courier", fontSize=9, leftIndent=20,
            backColor=colors.HexColor("#f5f5f5"), borderPadding=5,
        )
        self.warning = ParagraphStyle(
            name="Warning", parent=self.normal, backColor=colors.HexColor("#fff3cd"), borderPadding=10,
            borderColor=colors.HexColor("#ffc107"), borderWidth=1, spaceBefore=10, spaceAfter=10,
        )
        self.cell = ParagraphStyle("Cell", parent=sample["Normal"], fontSize=8.5, leading=10.5)

    def table(self, rows: list, widths: list) -> Table:
        """A guide table. Its body cells are Paragraphs, so long text wraps
        inside its column: as plain strings, the type, source and purpose
        tables' longer rows ran off the page."""
        rows = [rows[0]] + [[Paragraph(escape(str(c)).replace("\n", "<br/>"), self.cell) for c in row]
                            for row in rows[1:]]
        table = Table(rows, colWidths=[width * inch for width in widths])
        table.setStyle(TABLE_STYLE)
        return table

    def overview(self) -> list:
        return [
            Paragraph("BitcoinTX CSV Import Guide", self.title),
            Spacer(1, 10),
            Paragraph("Overview", self.heading1),
            Paragraph(
                "The CSV Import feature allows you to bulk-import your Bitcoin transaction history "
                "into BitcoinTX. This is useful for:",
                self.normal
            ),
            Paragraph("• Setting up a new installation with existing data", self.bullet),
            Paragraph("• Migrating from another tracking system", self.bullet),
            Paragraph("• Restoring from a CSV backup", self.bullet),
            Paragraph(
                "<b>Important:</b> The database must be empty before importing. "
                "Then every cost basis is figured from one complete history. If you have existing "
                "transactions, delete them first from the Settings page. To add an exchange's "
                "own CSV export to a ledger in use, use Settings → Import from an exchange instead.",
                self.warning
            ),
        ]

    def quick_start(self) -> list:
        steps = [
            ("Step 1: Download the Template",
             "Go to Settings → Data Management and click \"Template\" under Import Transactions (CSV). "
             "This gives you a CSV file with the correct column headers and sample rows."),
            ("Step 2: Fill in Your Data",
             "Open the template in a spreadsheet application (Excel, Google Sheets, etc.) "
             "and replace the sample rows with your actual transaction data. "
             "Delete any sample rows you don't need. A blank row is skipped."),
            ("Step 3: Preview the Import",
             "Upload your CSV file and click \"Preview\". The system validates all rows and "
             "shows you any errors or warnings. Fix any issues before proceeding."),
            ("Step 4: Execute the Import",
             "If the preview shows no errors, click \"Import N Transactions\" to create all transactions. "
             "The import is atomic – if anything fails, no transactions are created."),
        ]
        story = [Paragraph("Quick Start Guide", self.heading1)]
        for title, text in steps:
            story += [Paragraph(title, self.heading2), Paragraph(text, self.normal)]
        return story

    def field_reference(self) -> list:
        return [
            Paragraph("Field Reference", self.heading1),
            Paragraph("CSV Columns", self.heading2),
            self.table(COLUMNS, [1.3, 0.9, 4.5]),
            Paragraph(
                "Settings > Export CSV writes these same columns, so an export imports back to the same ledger.",
                self.normal
            ),
            Paragraph("Transaction Types", self.heading2),
            self.table(TYPES, [1.3, 5.4]),
            Paragraph("Account Names", self.heading2),
            Paragraph(
                "Bank, Wallet, Exchange USD and Exchange BTC always mean your first bank, wallet and exchange, "
                "as in BitcoinTX 1.x's files, whatever they are called now. BTC Fees and USD Fees are the "
                "ledger's own: no row names them.",
                self.normal
            ),
            self.table(ACCOUNTS, [1.5, 5.2]),
            Paragraph("Source Values (for Deposits)", self.heading2),
            self.table(SOURCES, [1.3, 5.4]),
            Paragraph("Purpose Values (for BTC Withdrawals)", self.heading2),
            self.table(PURPOSES, [1.3, 5.4]),
        ]

    def account_rules(self) -> list:
        return [
            Paragraph("Account Rules by Transaction Type", self.heading1),
            Paragraph(
                "Each transaction type has specific account requirements. "
                "The system enforces these rules during validation.",
                self.normal
            ),
            self.table(ACCOUNT_RULES, [1.0, 1.3, 1.3, 3.1]),
        ]

    def date_formats(self) -> list:
        return [
            Paragraph("Supported Date Formats", self.heading1),
            Paragraph(
                "The following date formats are accepted. ISO8601 with timezone is recommended. "
                "A date or time without a timezone is read in your tax timezone (Settings → Account), and a "
                "date alone means noon that day, so it stays in the right tax year. A date with slashes is "
                "read month first; written year first, it reads only one way:",
                self.normal
            ),
            self.table(DATE_FORMATS, [2.5, 2.5]),
        ]

    def examples(self) -> list:
        story = [
            Paragraph("Example Rows", self.heading1),
            Paragraph(
                "Below are example CSV rows for each transaction type. "
                "Use these as templates for your own data.",
                self.normal
            ),
        ]
        for title, row in EXAMPLES:
            story += [Paragraph(title, self.heading2), Paragraph(row, self.code)]
        return story

    def troubleshooting(self) -> list:
        footer = ParagraphStyle(name="Footer", parent=self.normal, alignment=1, textColor=colors.gray)
        return [
            Paragraph("Troubleshooting", self.heading1),
            Paragraph("Common Errors", self.heading2),
            self.table(COMMON_ERRORS, [2.8, 3.9]),
            Spacer(1, 10),
            Paragraph(
                "<b>Tip:</b> Use the Preview feature to validate your CSV before importing. "
                "Fix all errors shown in red before clicking \"Import N Transactions\".",
                self.warning
            ),
            Spacer(1, 12),
            Paragraph("Generated by BitcoinTX • For more help, visit the project repository", footer),
        ]


if __name__ == "__main__":
    generate_csv_instructions_pdf()
