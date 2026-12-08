# Data format

A portfolio is one folder with four CSV files plus the documents they point to.
Paths are relative to the folder.

Excel exports work as they are: a UTF-8 BOM is ignored, headers are matched without case or spaces
(`Project ID` = `project_id`), and money may be written `$375,000`.

**Dates:** `2027-03-01` (preferred), `2027/03/01`, `01-Mar-27`, `01-Mar-2027`, `01 Mar 2027`, `Mar 01, 2027`,
or a date-time such as `2027-03-01 00:00:00`. Slash dates like `03/01/2027` are refused on purpose: they mean
different days in the US and in India. The error names the file and row.

## projects.csv

| Column | Meaning |
|---|---|
| `project_id` | Short id used everywhere else, e.g. `SITE-A` (required) |
| `name` | Display name |
| `location` | City / state (display only) |
| `energization_date` | Planned energization (display only) |
| `cost_of_delay_usd_per_day` | Cost of one day of delay at this site. Used for delay cost and swap value (required) |
| `notes` | Free text |

## equipment_register.csv

One row per long-lead unit (an export from the PO log / OFCI tracker).

| Column | Meaning |
|---|---|
| `unit_id` | Unique id, e.g. `TX-A2` (required) |
| `project_id` | Owning project (required) |
| `tag` | Drawing tag |
| `equipment_type` | `transformer` or `switchgear` are screened; other types (e.g. `generator`) are forecast by `slip_radar` only (required) |
| `description`, `vendor`, `po_number` | As on the PO. `vendor` is matched against the delivery history |
| `status` | `in_fabrication`, `shipped` or `delivered` (required). Any other value is treated as not shipped yet |
| `promised_ship_date` | Vendor's current promise. Without it a not-yet-shipped unit is `UNKNOWN` and flagged |
| `actual_ship_date` | If shipped |
| `delivered_date` | If delivered |
| `location` | Where the unit is (yard, site) or ships from (factory). Must match `lanes.csv` |
| `need_on_site_date` | From the schedule (P6 export) (required) |
| `datasheet` | Approved submittal / datasheet for this unit (`.txt`, `.md` or `.pdf`). Units without one are never offered as donors |
| `slot_spec` | Spec section that governs this unit's slot. Needed for the late unit |
| `feeds` | Unit ids this unit feeds, `;`-separated (transformer -> its switchgear) |
| `fed_by` | Unit ids feeding this unit (switchgear -> its transformer) |

## delivery_history.csv

Past orders, used for P50/P90 slip. At least 5 rows per vendor and type give a vendor-specific estimate;
otherwise GearShift falls back to all vendors for that type, then to all history, and says so.

| Column | Meaning |
|---|---|
| `vendor`, `equipment_type`, `po_number` | As above (`vendor`, `equipment_type` required) |
| `promised_ship_date`, `actual_ship_date` | Promise vs reality (required) |

## lanes.csv (optional)

Transit time from a location to a project. Missing lanes default to 10 days and are flagged as an assumption.

| Column | Meaning |
|---|---|
| `location` | Same text as the register's `location` (case is ignored) |
| `project_id` | Destination |
| `transit_days` | Days in transit |

## Documents

* Datasheets: whatever the vendor sends. Lines like `Impedance (%Z): 4.50 % (tested)`, `Rated power: 2500 kVA`,
  `Primary Voltage 13800 Delta`, `Short-circuit current rating: 65 kA`, `Dims: 190in W x 70in D x 92in H`,
  `Weight approx. 4,300 kg` are read directly, as are PDF tables that put the label and the value on separate lines
  (read with lower confidence). Write "tested" next to a tested impedance so no tolerance is applied to it.
* Spec sections: `shall` statements. Words like `not less than`, `maximum`, `+/- 7.5%`, `between 5.5% and 6.0%`
  set the comparison. A design-basis line mentioning an infinite bus and the minimum transformer impedance turns on
  the worst-case calculation. If the spec states no impedance tolerance, 7.5% (liquid-filled) or 10% (dry-type) is
  assumed and flagged.
