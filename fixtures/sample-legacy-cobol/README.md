# sample-legacy-cobol

The harness's legacy-modernisation fixture (M12, SDD 06, REQ-MIG-002, REQ-MIG-005): a small COBOL batch program and
its characterisation suite, run on the legacy side with GnuCOBOL in the runner image.

| Path | What |
|---|---|
| `legacy/src/INTCALC.cbl` | The daily interest batch: reads `ACCTIN`, writes `INTOUT`, one record per account |
| `legacy/copybooks/ACCTREC.cpy`, `INTREC.cpy` | The fixed-width record layouts, amounts in `COMP-3` packed decimal |
| `legacy/jcl/INTCALC.jcl` | How the batch runs on the mainframe (DD names `ACCTIN`, `INTOUT`) |
| `.harness/re/rules/register.json` | The rules as rules-extractor writes them (status `reviewed`; the SMEs' B4 review confirms them) |
| `migrated/src/main/java/` | The interest batch migrated to Java (M12b): the stand-in for java-engineer's build, copied into `src/` by the e2e and the fixtures check; `migrated/seeded/no-truncation.patch` is a target that drops BR-INT-008, which the suite fails |
| `tests/characterisation/` | The characterisation suite (Maven, JUnit 5, Cucumber): batch snapshots, Gherkin tagged `@rule:<id>`, rounding properties; one `BatchAdapter` interface with a legacy adapter (GnuCOBOL) and a target adapter (the migrated Java program under `src/main/java`, arriving with M12b) |

What the program does on purpose: interest `ROUNDED` (half away from zero), tax truncated (no `ROUNDED`), a tier
bonus and a fee at strict thresholds, and a result too large for its field silently keeping its low-order digits
(no `ON SIZE ERROR`; rule BR-INT-008, found by the property test on the legacy side).

Run the suite on the legacy side (needs `cobc`, so in the runner image):

```bash
mvn -B -Dcharacterisation.adapter=legacy -f tests/characterisation/pom.xml test
# or, inside a change: harness characterise run --adapter legacy --node <B7 node>
```

`-Dcharacterisation.out=<dir>` makes every case write its canonical output (`<case>.json`, decimals as strings) for
the equivalence diff. The target side fails until the migrated program exists (red first).
