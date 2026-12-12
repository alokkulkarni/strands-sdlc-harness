---
name: numeric-semantics
description: How numbers, money, text order and time behave in legacy and modern systems — decimal precision, rounding modes, COBOL COMP-3, EBCDIC collation, dates and time zones — and how to preserve them. Use when extracting rules, planning a migration or writing characterisation tests.
---

# Numeric semantics

A migration that changes how a number rounds or how text sorts changes the business. Find the semantics
in the source, write them down as rules, and pin them with characterisation tests.

## Decimals and money

- Record each field's precision and scale (`PIC S9(7)V99` is 9 digits, 2 after the point).
- Target types: a decimal type with the same precision and scale, or integer minor units. A binary float
  (`double`, JavaScript `number` for money) is a defect: flag it.
- Intermediate results: note where the source truncates or rounds an intermediate (COBOL `COMPUTE`
  without `ROUNDED` truncates).

## Rounding modes

Name the mode for every rounding: half-up, half-even (banker's), half-down, up, down (truncate), ceiling,
floor. Test the boundaries (`x.xx5`, negatives, the largest value the field holds), and cover rounding
and limits with property-based tests over wide ranges (SDD 06).

## Packed and binary fields

- `COMP-3` (packed decimal): two digits per byte, the sign in the last nibble (`C` positive, `D`
  negative, `F` unsigned). Decode exactly; never through a float.
- `COMP` / `COMP-4` binary: size by digits (1–4 → 2 bytes, 5–9 → 4, 10–18 → 8); big-endian (IBM's
  default; `COMP-5` and some dialects are native-endian).

## Text order

EBCDIC sorts lowercase before uppercase and letters before digits; ASCII and Unicode do the reverse.
Any sort, range check or key comparison that moves platforms needs an explicit collation and a test with
mixed case and digits.

## Dates and time

- Record each date's format, calendar and time zone; legacy systems often store local time without a zone.
- Convert at the boundary with an explicit zone; test the DST changes and the end of month and year.
