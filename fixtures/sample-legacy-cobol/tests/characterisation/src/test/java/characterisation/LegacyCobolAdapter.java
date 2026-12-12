package characterisation;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;
import java.util.concurrent.TimeUnit;

/**
 * The legacy side: compiles legacy/src/INTCALC.cbl with GnuCOBOL (the runner image's cobc) once, with every option
 * explicit (dialect, copybook path), then runs it with the files assigned as the JCL's DD names: DD_ACCTIN and
 * DD_INTOUT (GnuCOBOL's file mapping). The program's environment is only what it needs.
 */
public final class LegacyCobolAdapter implements BatchAdapter {
  private final Path root;
  private Path program;

  public LegacyCobolAdapter(Path root) {
    this.root = root;
  }

  @Override
  public String name() {
    return "legacy";
  }

  private synchronized Path program() throws Exception {
    if (program != null) return program;
    Path dir = Characterisation.scratch("legacy-build");
    Path exe = dir.resolve("INTCALC");
    exec(
        List.of(
            "cobc", "-x", "-std=default",
            "-I", root.resolve("legacy/copybooks").toString(),
            "-o", exe.toString(),
            root.resolve("legacy/src/INTCALC.cbl").toString()),
        Map.of(),
        dir);
    program = exe;
    return exe;
  }

  @Override
  public void run(Path input, Path output, Path work) throws Exception {
    exec(
        List.of(program().toString()),
        Map.of("DD_ACCTIN", input.toString(), "DD_INTOUT", output.toString()),
        work);
  }

  private static void exec(List<String> command, Map<String, String> env, Path cwd) throws Exception {
    ProcessBuilder pb = new ProcessBuilder(command).directory(cwd.toFile()).redirectErrorStream(true);
    Map<String, String> e = pb.environment();
    String path = e.getOrDefault("PATH", "/usr/bin:/bin");
    e.clear();
    e.put("PATH", path);
    e.put("LANG", "C");
    e.putAll(env);
    Path log = cwd.resolve("process.log");
    pb.redirectOutput(log.toFile());
    Process p;
    try {
      p = pb.start();
    } catch (IOException err) {
      throw new IllegalStateException(command.get(0) + " is not on PATH: the legacy adapter needs GnuCOBOL (cobc)", err);
    }
    if (!p.waitFor(5, TimeUnit.MINUTES)) {
      p.destroyForcibly();
      throw new IllegalStateException(String.join(" ", command) + " timed out");
    }
    if (p.exitValue() != 0)
      throw new IllegalStateException(
          String.join(" ", command) + " exited " + p.exitValue() + ":\n" + Files.readString(log, StandardCharsets.UTF_8));
  }
}
