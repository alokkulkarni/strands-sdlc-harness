package characterisation;

import static org.junit.jupiter.api.Assertions.assertEquals;

import java.io.IOException;
import java.math.BigDecimal;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.stream.Stream;
import org.junit.jupiter.api.DynamicTest;
import org.junit.jupiter.api.TestFactory;

/**
 * Batch snapshots (golden master, SDD 06 §3): each snapshots/<case>/ holds input.psv (accounts, one per line:
 * id|type|balance|rateBp|days) and expected.psv (the legacy program's output records as recorded, decoded:
 * id|interest|tax|fee|newBalance|status). The output must match the snapshot record for record, exactly.
 */
class BatchSnapshotTest {
  @TestFactory
  Stream<DynamicTest> snapshots() throws IOException {
    Path dir = Characterisation.module().resolve("snapshots");
    List<Path> cases;
    try (Stream<Path> list = Files.list(dir)) {
      cases = list.filter(Files::isDirectory).sorted().toList();
    }
    if (cases.isEmpty()) throw new IllegalStateException("no snapshots under " + dir);
    return cases.stream().map(c -> DynamicTest.dynamicTest(c.getFileName().toString(), () -> check(c)));
  }

  private static void check(Path c) throws Exception {
    List<AccountRecord> accounts = new ArrayList<>();
    for (String row : rows(c.resolve("input.psv"))) {
      String[] f = row.split("\\|", -1);
      accounts.add(new AccountRecord(f[0], f[1], new BigDecimal(f[2]), Integer.parseInt(f[3]), Integer.parseInt(f[4])));
    }
    List<InterestRecord> out = Characterisation.runBatch(accounts);
    Characterisation.record("snapshot-" + c.getFileName(), out);
    List<String> expected = rows(c.resolve("expected.psv"));
    assertEquals(expected, out.stream().map(InterestRecord::toRow).toList(), "snapshot " + c.getFileName());
  }

  private static List<String> rows(Path file) throws IOException {
    return Files.readAllLines(file).stream().filter(l -> !l.isBlank() && !l.startsWith("#")).toList();
  }
}
