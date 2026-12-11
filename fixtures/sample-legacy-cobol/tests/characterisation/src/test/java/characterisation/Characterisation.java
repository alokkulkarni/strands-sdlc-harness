package characterisation;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;

/** Where things are, which adapter runs, and where canonical outputs go (harness characterise run sets them). */
public final class Characterisation {
  private Characterisation() {}

  /** The repository root: two levels above this module (tests/characterisation). */
  public static Path root() {
    String base = System.getProperty("basedir", System.getProperty("user.dir"));
    return Path.of(base).resolve("../..").toAbsolutePath().normalize();
  }

  /** The module's own directory (snapshots live here). */
  public static Path module() {
    return root().resolve("tests/characterisation");
  }

  private static BatchAdapter adapter;

  /** The adapter -Dcharacterisation.adapter names; the suite refuses to guess. */
  public static synchronized BatchAdapter adapter() {
    if (adapter != null) return adapter;
    String name = System.getProperty("characterisation.adapter", "");
    adapter =
        switch (name) {
          case "legacy" -> new LegacyCobolAdapter(root());
          case "target" -> new TargetJavaAdapter(root());
          default ->
              throw new IllegalStateException(
                  "set -Dcharacterisation.adapter=legacy or target (was \"" + name + "\")");
        };
    return adapter;
  }

  /** A fresh scratch directory: under TMPDIR when the runner sets it (the harness keeps work in its project). */
  public static Path scratch(String prefix) throws IOException {
    String base = System.getenv("TMPDIR");
    return base == null || base.isEmpty()
        ? Files.createTempDirectory("characterisation-" + prefix + "-")
        : Files.createTempDirectory(Path.of(base), "characterisation-" + prefix + "-");
  }

  /** Runs the adapter on records, returning the decoded output records. */
  public static List<InterestRecord> runBatch(List<AccountRecord> accounts) throws Exception {
    Path work = scratch("run");
    Path in = work.resolve("ACCTIN.dat");
    Path out = work.resolve("INTOUT.dat");
    Files.write(in, AccountRecord.encodeAll(accounts));
    adapter().run(in, out, work);
    return InterestRecord.decodeAll(Files.readAllBytes(out));
  }

  /**
   * Writes a case's canonical output (decimals as strings, never floats) to -Dcharacterisation.out, when set: the
   * equivalence diff compares the legacy and target files of the same case.
   */
  public static void record(String caseId, List<InterestRecord> records) throws IOException {
    String dir = System.getProperty("characterisation.out", "");
    if (dir.isEmpty()) return;
    StringBuilder json = new StringBuilder("{\"case\":").append(Canonical.quote(caseId));
    json.append(",\"records\":[");
    for (int i = 0; i < records.size(); i++) {
      if (i > 0) json.append(',');
      json.append(records.get(i).toJson());
    }
    json.append("]}\n");
    Path file = Path.of(dir).resolve(Canonical.fileName(caseId));
    Files.createDirectories(file.getParent());
    Files.writeString(file, json);
  }
}
