# 5-Minute Presentation Script

*About 650 words at a normal pace. Screens refer to the live app or to `screenshots/`.*

---

**[0:00 – 0:40] The problem** — *title slide, then screenshot 01*

"Every week, decisions are made on CSV and Excel extracts: customer lists, order lines, HR records. Nobody checks them systematically. Duplicate customers inflate counts, orders appear to ship before they were placed, and prices drift from the master list. When someone does check, they scroll through a spreadsheet, and the next person does it differently.

I built DataPulse to replace that with a measurement that can be repeated and audited."

**[0:40 – 1:40] What it does: live demo** — *upload customers.csv → Executive Dashboard (02)*

"I load a customer file: 5,100 records. In under a second it is profiled, every column's meaning is inferred (e-mail, phone, date, category), and it is checked against six standard dimensions: completeness, validity, uniqueness, consistency, accuracy and timeliness.

The score is 97.97. That reads as 'of everything we could check, 97.97 % passed'. But look at the rating: **Fair**, not Good. One critical issue caps it: 58 customers share an e-mail address. A plain average would hide that, so the band is gated. Also notice that accuracy says **Not assessed**. Without trusted reference data, nobody can show the values are correct, so I don't pretend they are."

**[1:40 – 2:30] Explainability** — *Issues page (04), Methodology (10)*

"Every issue says which rows are affected, why it matters, and how to fix it, ranked by severity and breadth. Each finding is labelled as automatic, rule-based, reference-based or statistical. Anomalies, like an income of 2 million, are listed for review but never lower the score, because they might be real.

The Methodology page shows the full calculation, dimension by dimension. A data owner can recompute the score by hand."

**[2:30 – 3:20] Acting on it** — *Cleaning Studio (06), Assistant (07), Reports (08)*

"The Cleaning Studio builds a plan from the issues. Risky steps, like merging duplicate customers, start switched off. I preview and apply, and it always works on a copy. Records usable as-is go from 59 % to 75 %. Every changed row is flagged and logged, and the original is untouched.

Managers can ask the assistant, in English or Arabic, 'why is my score low?'. It only sees the computed results, with personal data masked, and every number in its answer is checked against those results. Without an API key, a deterministic assistant answers instead.

One click produces the PDF for management and an Excel workbook for analysts."

**[3:20 – 4:20] Does it actually work? Evidence** — *RESULTS.md table*

"I didn't want to claim it works. I measured it. I generated four business datasets with 62 types of defects injected at known rows.

- With business rules configured, it found **61 of 62 defect types**, with precision above 0.99 and recall above 0.99.
- With no configuration at all, precision was 1.0: no false alarms on the labelled defects.
- On defect-free data it scores exactly 100.
- It processes **one million rows in 45 seconds**.
- And there are **117 automated tests**.

Measuring also found real bugs. The cleaned export was corrupting phone numbers. Hash randomisation was breaking the history. Each one now has a regression test."

**[4:20 – 5:00] Limitations and next steps** — *closing slide*

"Honest limitations: the detection numbers come from synthetic data where I designed both the defects and the checks, so they are an upper bound. I have run it on one real public file, 112,000 Arabic municipal reports, and that run found three bugs in my own platform, now fixed. That is exactly why more real data comes next. The live AI path has only been tested with a mock. Reports are English-only.

Next: a six-week pilot on two real extracts with their data owners, measuring precision on labelled flags and hours saved. Then connectors and scheduled monitoring.

DataPulse turns 'I think the data is fine' into a number you can trace, a list you can act on, and a trend you can manage. Thank you."
