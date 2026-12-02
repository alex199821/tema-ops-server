# Report style (PDF)

Weekly and monthly sales reports for Tema's CEO, in Georgian. Code builds the PDF and an AI writes the
text; both follow this file. The source is the Figma file "Tema design system"
(https://www.figma.com/design/7HkqUXmTndesMwWMlOGJjm): colours from the `Primitives` and `Color` collections
(mode **White**), spacing from `space/*`, cover from the frame "Report cover / A4". All numbers below are
made up.

## 1. Page

- A4 portrait, 210 × 297 mm (595 × 842 pt). White page. 1 mm = 2.835 pt.
- Margins: 17 mm (48 pt) left, right and bottom; content starts 28 mm from the top. Content area 176 × 252 mm.
- Grid: 6 columns of 26 mm with 4 mm gutters. Blocks span 2, 3, 4 or 6 columns.
- Spacing: the Figma `space/*` steps in pt only: 4 · 8 · 12 · 16 · 24 · 32 · 48. Heading → content 12 pt,
  block → block 24 pt, section → section 48 pt, chart title → chart 8 pt, chart → note 4 pt.
- Header (every page except the cover): logo top-left at 10 mm from the top; period on the right
  ("ნოემბერი 2026"), 8 pt, iron, its baseline on the logo's bottom edge.
- Footer: baseline 10 mm from the bottom. Left: report name ("თვის გაყიდვების ანგარიში"); right: page "3 / 8".
  8 pt, iron.
- Page order: cover → summary (3 stat tiles + "what changed" lines) → branches → store vs Wolt →
  day vs night → products.
- Never split a table row, a chart and its title, or a stat tile across pages. A section never starts in the
  bottom quarter of a page. A long table repeats its header row on the next page.
- Cover (as in Figma, where 1 px = 1 pt): logo at 17 / 17 mm. Kicker at 70 mm from the top: report name,
  16/24 pt SemiBold, iron. Title under it: the period on 2 lines ("ნოემბერი / 2026"), 48/52 pt, black.
  Subtitle: 16/24 pt Regular, iron ("ყველა ფილიალი, ადგილზე და Wolt"). Footnote at 176 mm: "მომზადდა
  2 დეკემბერი 2026", 12/16 pt, iron. Bottom 106 mm: the "Night poster band" exported from Figma as one SVG,
  full bleed. Never redraw it.

## 2. Type

Code splits every string into runs by script. Georgian letters (U+10A0–10FF, U+1C90–1CBF, U+2D00–2D2F) go
in Noto Sans Georgian at the same weight as the Archivo next to them; Georgian in Bowlby headlines: see OPEN.
Digits, ₾, %, +, − and Latin words (Wolt) always stay in Archivo, or in Bowlby One inside headlines.

| Role | Font | Size / leading | Colour |
|---|---|---|---|
| Cover title | Bowlby One, uppercase | 48/52 pt | black |
| Section heading | Bowlby One, uppercase, +0.3 pt tracking | 18/22 pt | black |
| Block title (chart, table) | Archivo Bold | 11/15 pt | black |
| Body, "what changed" lines | Archivo Regular | 10/15 pt | black |
| Stat number | Archivo ExtraBold, −0.3 pt tracking | 24/28 pt | black |
| Stat label, table header | Archivo SemiBold | 8/11 pt | iron |
| Table text | Archivo Regular | 9/13 pt | black |
| Table numbers | Archivo SemiBold, tabular figures (`tnum`) | 9/13 pt | black |
| Notes, sources, axis labels, header, footer | Archivo Regular | 8/11 pt | iron |

- Nothing smaller than 8 pt. No sizes other than the ones in this table.
- Sentence case everywhere except Bowlby headlines.
- Check before first use: if Archivo or Bowlby One has no ₾ glyph (U+20BE), set ₾ in Noto Sans Georgian.

## 3. Colours

| Name | Hex | Job |
|---|---|---|
| black | `#181717` | text, current-period series, logo lines, total-row line |
| white | `#FFFFFF` | page |
| red | `#DA3533` | logo ridge and the cover band only. Never data, never "down". |
| iron | `#5E5959` | secondary text (labels, notes, header, footer, axes); **no change** (neutral) |
| ash | `#8E8989` | previous-period line (dashed). Never text (3.4:1). |
| mist | `#DAD6D5` | rules, gridlines, previous-period bars |
| chalk | `#F3F1F0` | table header fill |
| sage-deep | `#4E6649` | **up**: text and arrows (6.3:1 on white) |
| terracotta-deep | `#A8461F` | **down**: text and arrows (5.9:1) |
| sage / terracotta | `#84987F` / `#C8623A` | up / down bar fills only |
| mustard | `#F2A91F` | second series: Wolt, day shift. Sparingly. |
| mustard-deep | `#8A6416` | data problems only ("no data for 3 Dec") |

- Black-and-white print: sage-deep and terracotta-deep both turn ≈ 38% grey, so up/down always also has the
  sign and the arrow. Black ≈ 12%, mustard ≈ 71%, mist ≈ 84%: mustard and mist only together with direct labels.

## 4. Numbers

- Money: whole lari, groups of 3 split by a no-break space, ₾ after a no-break space: **12 450 ₾**,
  **850 ₾**, **1 250 ₾**. Averages (check, price) get 2 decimals: **14.35 ₾**. Point as the decimal mark.
- No short forms anywhere, chart axes included: 10 000, not 10k or 10 ათ.
- Change: one decimal, always signed, real minus U+2212: **+4.2%**, **−8.4%**. No space before %.
- No change: when the change is under 1.0% either way, still print it (**+0.6%**), but in iron with the flat icon.
- No comparison possible (branch not open in the whole earlier period, value 0): print **—**, with a note.
- Shares: whole per cent (**31%**); a change in share in percentage points, one decimal: **+2.4 პ.პ.**
- Counts (checks, items): whole, same grouping: **1 240**.
- Dates: day, Georgian month, year, no leading zero: **2 დეკემბერი 2026**. Ranges with an en dash:
  **23–29 ნოემბერი 2026**. A week runs Monday to Sunday.
- Shifts: day 09:00–21:00, night 21:00–09:00. A night belongs to the date it starts.
- Every number shows its period, and every change shows what it is compared with:
  "გაყიდვები, ნოემბერი 2026 · 48 250 ₾ · ▲ +4.2% (ოქტომბერი 2026: 46 300 ₾)".
- Like with like: a total compares only branches open in both periods. A branch that opened in between is
  shown on its own. This is the glossary rule.
- Code formats every number. The AI copies numbers exactly as given and never calculates or rounds them itself.

## 5. Tables

- Width 176 mm (6 columns) or 116 mm (4 columns). At most 6 columns and 8 rows. Longer tables split.
- Header row: chalk fill, 7 mm tall, 8 pt SemiBold iron. Body rows: 6.5 mm, 9 pt. Cell padding: 2 mm left and
  right.
- Lines: 0.5 pt mist under each row. Total row ("სულ"): 1 pt black line above, 7 mm tall, SemiBold.
  No vertical lines, no zebra stripes, no coloured cells or rows.
- Alignment: text left; numbers and change right, in tabular figures. Headers align with their column.
- Change cell: arrow icon (`icon/arrow-up`, `icon/arrow-down`, `icon/minus` from Figma, 7 pt) + 2 pt + the signed
  % in SemiBold, in sage-deep, terracotta-deep or iron.
- Branch rows always follow the glossary order (branch id), total last. Units go in the cells (12 450 ₾), not in the header.
- The Figma `Table row`, `Stat` and `Change` samples (left-aligned "₾ 18,420", unsigned "4.2%") are older. In PDFs
  this file wins.

## 6. Charts

| Question | Chart |
|---|---|
| Trend over time (8+ points) | line: this period 1.5 pt black, comparison 1 pt ash dashed (3 pt dash, 2 pt gap) |
| Short period (≤ 7 points, e.g. days of a week) | columns: this period black, comparison mist, side by side |
| Branch vs branch | horizontal bars, largest first, all black, value at the bar end |
| Store vs Wolt | one 100% horizontal bar per branch: store black, Wolt mustard, share labels on the bar |
| Day vs night | same as store vs Wolt: night black, day mustard |
| What went up or down | bars left/right from a 0.75 pt black zero line, ranked by change in ₾; up sage, down terracotta; label "+1 040 ₾ · +8.4%" |
| One number vs last period | a stat tile, not a chart |

- Sizes: full width 176 × 70 mm, half width 86 × 62 mm.
- Every chart has a title (block title style). A subtitle says what, the unit and the period
  ("გაყიდვები დღეების მიხედვით, ₾, 23–29 ნოემბერი 2026").
- Labels sit next to the data (line end, bar end) at 8 pt. Use a legend only when labels don't fit:
  top-left, one line, 8 pt.
- Gridlines: horizontal only, 0.5 pt mist. Baseline 0.75 pt black. Bars start at 0. Axis ticks use the number
  format without ₾; the unit goes in the subtitle.
- Stat tile: 2 columns wide (56 mm), 0.5 pt mist rule on top, 4 mm above the label; label → number → change line.
- Never: pie or donut, 3D, dual axes, stacked areas, smoothed lines, gradients, shadows, more than 3 series,
  rotated labels (use horizontal bars), red, Wolt's brand colours.

## 7. Logo

- Only from the Figma `Logo` component set, exported as SVG. Never retype it, and never type თემა in a font.
- Cover: `Layout=Bilingual` (თემა + skyline + TEMA), 90 mm wide (≈ 16 mm tall), top-left at 17 / 17 mm.
- Page header: `Layout=Horizontal`, 5 mm tall (≈ 22 mm wide).
- Minimum width: Horizontal 20 mm, Bilingual 45 mm. Clear space on all sides: the height of the T.
- On white: black lines + red ridge. On the black cover band: white lines + red ridge. Never stretch, recolour,
  outline or shadow it.

## 8. Text (for the AI)

- Georgian, plain, sentence case. Latin only for Wolt, numbers and ₾.
- Facts first. Each line says where, what, how much, and against what. At most 20 words per sentence.
  No adjectives ("excellent", "worrying"), no "!", no emoji.
- "What changed" line, at most 5 of them, biggest change in ₾ first, only changes of 1.0% or more:
  `[ფილიალი / Wolt]: [მაჩვენებელი] [±x.x%] — [ახლა] ([წინა პერიოდი]: [მაშინ]).`
  Example: "სანაპირო: გაყიდვები −8.4% — 11 410 ₾ (წინა კვირა: 12 450 ₾)."
- Nothing moved: "ყველა ფილიალი სტაბილურია: ცვლილება 1%-ზე ნაკლებია."
- No guessed reasons ("ალბათ", "სავარაუდოდ", "ამინდის გამო"). State a cause only when it is a recorded fact
  passed in with the data (e.g. "closed 4–5 November"). Otherwise:
  "მიზეზის დასადგენად საჭიროა დამატებითი ანალიზი."
- Branch names exactly as in `src/tema_ops/agent/glossary.md`.

## 9. Don'ts

- No red in data, and no red for "down".
- No meaning by colour alone. No number without its period.
- No guessed reasons, no numbers the AI calculated.
- No hyphen as a minus, no "k", no unsigned changes.
- No pies, 3D, gradients or shadows.
- No horizontal bands of black + red + mustard stacked (reads as the German flag).
- No real sales numbers in this repo (it is public), in examples or templates.

## OPEN

**Georgian headline font.** Bowlby One has no Georgian letters. Until this is decided, code uses Noto Sans
Georgian Black in Mtavruli (capitals: code maps U+10D0–10FA to U+1C90–1CBA), as on the website. Digits and
Latin words in headlines stay in Bowlby One.

| Option | Pros | Cons |
|---|---|---|
| Noto Sans Georgian Black | free (OFL, PDF embedding allowed); Unicode; Mkhedruli + Mtavruli; same family as the body text; already on the website | plain; you said it doesn't match Bowlby |
| Adapter Georgian, Black (Rosetta) | you liked the specimen; heavy; Unicode; Mkhedruli + Mtavruli | paid; price and PDF-embedding terms not confirmed; not tried in a report |
| FiraGO Heavy (bBoxType) | free (OFL); Unicode; has Mtavruli; Bold already tried in the hero | neutral grotesque, not bubbly; the Heavy file is not on this Mac |
| Datebashvili 2.0 | closest to Bowlby's weight and width of the Unicode fonts tested | no Mtavruli; licence unknown; ₾ not checked |
| Old-encoding fonts tested (Dino, Grotesk, G_NMmamuk, LGV Bebas Neue…) | Dino is the closest to Bowlby so far | not Unicode: the PDF text would copy and search as Latin gibberish; needs converting; licence unknown |

Also open: Mtavruli (capitals, like Bowlby) or Mkhedruli for Georgian headlines.

Not done yet: the font files (Archivo, Bowlby One, Noto Sans Georgian) are not in the repo or on this Mac.
Getting them is a download, so it waits for your yes. The Georgian wording here also needs a native read.
