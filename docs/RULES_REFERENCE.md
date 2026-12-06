# Rules Reference

Rules are written in YAML. You can upload a rules file next to the dataset on **Data Sources** or edit the rules in **Rules & Scoring**. Examples are in `config/rules/`.

**How rules combine.** DataPulse first *suggests* rules from the profile: types, non-negative numbers, no future dates, key candidates, and date-order rules between related columns. Your rules then override the suggestions field by field. Set `disable_auto: true` to use only your own rules. Unknown sections or keys are rejected with an error, so a typo can't silently switch a rule off.

```yaml
dataset: customers
as_of: "2026-12-01"            # reference date for future-date and freshness checks (default: today)
primary_key: [customer_id]     # uniqueness is checked on these columns
disable_auto: false

columns:
  customer_id: {type: identifier, required: true, unique: true, pattern: "^CUST-\\d{6}$", criticality: high}
  email:       {type: email, unique: true, unique_case_insensitive: true}
  termination_date: {type: date, optional: true}          # blanks are expected → not penalised
  country:
    reference: {dataset: countries, column: country_name}  # value must exist in a reference file
    reference_kind: domain                                  # domain → validity; foreign_key → consistency
  loyalty_tier: {type: categorical, allowed_values: [Bronze, Silver, Gold, Platinum]}
  annual_income: {type: float, min: 0, criticality: low}
  signup_date: {type: date, no_future: true, min_date: "2000-01-01", dayfirst: true}
  manager_id:
    reference: {dataset: __self__, column: employee_id}     # self-reference inside the same file

row_rules:
  - name: updated_after_signup
    expression: "last_updated >= signup_date"
    description: "A record cannot be updated before the customer signed up."
    criticality: high          # high | medium | low (affects severity)
    dimension: consistency     # default

accuracy_rules:
  - name: price_matches_master
    column: unit_price
    key: product_id
    reference_dataset: product_master
    reference_key: product_id
    reference_column: list_price
    tolerance: 0.01            # absolute; or relative_tolerance: 0.005

freshness:
  - column: last_updated
    max_age_days: 730
```

## Column keys

| Key | Meaning | Dimension |
|---|---|---|
| `type` | `integer`, `float`, `date`, `email`, `phone`, `categorical`, `identifier`, `string`. Overrides the inferred type | validity |
| `required` / `optional` | `optional: true` excludes blanks from completeness. By default every column is scored | completeness |
| `unique`, `unique_case_insensitive` | Duplicate values are an issue. Keys are always compared after trimming spaces; the case-insensitive variant also ignores letter case | uniqueness |
| `pattern` | Regular expression the whole value must match | validity |
| `min`, `max` | Numeric range (inclusive) | validity |
| `min_date`, `max_date`, `no_future` | Date range; `no_future` is checked against `as_of` | validity |
| `allowed_values` | Closed list. Casing/spacing variants of a valid value are reported under *consistency* with a suggested mapping; other values go under *validity* | validity / consistency |
| `reference` + `reference_kind` | The value must exist in `reference.dataset[reference.column]` | validity (domain) / consistency (FK) |
| `dayfirst` | Resolves `03/04/2024` as 3 April. If omitted, it is inferred from unambiguous values | — |
| `criticality` | `high` / `medium` / `low`: adds +1 / 0 / −1 severity points | — |
| `notes` | Free text, shown in the rules editor | — |

## Expression language (row rules)

Expressions are parsed into a syntax tree and checked against a whitelist **before** any data is touched. `eval` is never used.

| Allowed | Examples |
|---|---|
| Column names | `ship_date`, `total_amount` |
| Numbers, strings, `True`/`False`/`None` | `0.05`, `'Terminated'` |
| Arithmetic `+ - * / %` | `quantity * unit_price` |
| Comparison `== != < <= > >=` (chains allowed) | `0 <= discount_pct <= 100` |
| Boolean `and or not` | `notnull(a) and a > 0` |
| Functions | `abs(x)`, `round(x, n)`, `isnull(x)`, `notnull(x)`, `lower(x)`, `days_between(start, end)` |

Rejected: attribute access (`a.__class__`), subscripts, comprehensions, lambdas, keyword arguments, any other function (`open`, `exec`, `__import__`), names starting with `__`, and expressions longer than 500 characters.

**Missing values.** If a referenced column is blank in a row, that row is *not evaluated* for the rule. Completeness already counts the blank, so this avoids penalising it twice. To test for presence itself, use `isnull`/`notnull`: rules that use them are evaluated on every row, as in `notnull(termination_date) == (status == 'Terminated')`.

**Types.** Columns are converted to their rule or inferred type before evaluation, so dates compare as dates and `days_between` returns whole days.

## Reference data

Upload reference CSV/XLSX files on **Data Sources**. The file name without its extension becomes the dataset name used in `reference.dataset` and `reference_dataset`. Bundled references: `countries` (with `aliases` used to suggest mappings), `customer_master`, `product_master`.
